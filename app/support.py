"""Grounded support: a model may request a tool, but facts come only from authorized data."""
import json
import logging
import os
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, AliasChoices

from app.models import Actor
from app.security import get_current_actor
from app.tracking import snapshot

router = APIRouter(prefix='/api/support', tags=['support'])
logger = logging.getLogger(__name__)


class SupportAsk(BaseModel):
    order_id: UUID
    question: str = Field(min_length=1, max_length=2000,
                          validation_alias=AliasChoices('question', 'message', 'query'))


def explain(data):
    status = data['status']
    if status == 'CANCELLED':
        reason, message = 'cancelled', 'Your order is cancelled.'
    elif status == 'DELIVERED':
        reason, message = 'delivered', 'Your order is marked delivered.'
    elif not data['paid']:
        reason, message = 'payment_pending', 'Payment has not been confirmed.'
    elif status == 'PLACED':
        reason, message = 'restaurant_acceptance', 'The restaurant has not accepted your order yet.'
    elif status == 'ACCEPTED':
        reason, message = 'restaurant_preparation', 'The restaurant is preparing your order.'
    elif not data['rider_id']:
        reason, message = 'rider_assignment', 'Your order is ready and awaiting a rider assignment.'
    elif not data['rider_online']:
        reason, message = 'rider_location_unavailable', 'A rider is assigned, but their latest location is unavailable.'
    elif status == 'READY':
        reason, message = 'rider_to_restaurant', 'Your assigned rider has not picked up the order yet.'
    else:
        reason, message = 'in_transit', 'Your order has been picked up and is in transit.'
    if data['eta_minutes'] is not None and status != 'DELIVERED':
        message += f" Approximate travel time: {data['eta_minutes']} minutes (not a guaranteed arrival time)."
    return reason, message


async def model_tool_call(question, order_id, data):
    """Real Gemini function-call round trip, with no model-controlled order access.
    Model prose is not returned to users: deterministic rendering prevents invented facts.
    """
    key = os.getenv('GEMINI_API_KEY')
    if not key:
        return None
    model = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite')
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
    tools = [{'functionDeclarations': [{'name': 'get_order_snapshot',
        'description': 'Retrieve the already-authorized order state, rider location availability and ETA.',
        'parameters': {'type': 'OBJECT', 'properties': {}}}]}]
    contents = [{'role': 'user', 'parts': [{'text': f'Use the order snapshot tool, then classify the question as status, eta, location, or delay. Question: {question}'}]}]
    async with httpx.AsyncClient(timeout=8) as client:
        headers = {'x-goog-api-key': key}
        first = await client.post(url, headers=headers, json={'contents': contents, 'tools': tools,
            'toolConfig': {'functionCallingConfig': {'mode': 'ANY', 'allowedFunctionNames': ['get_order_snapshot']}}})
        first.raise_for_status()
        content = first.json()['candidates'][0]['content']
        part = next(p for p in content['parts'] if p.get('functionCall', {}).get('name') == 'get_order_snapshot')
        call = part['functionCall']
        # Send only operational fields needed for classification, not actor IDs or precise coordinates.
        safe_data = {k: data[k] for k in ('status','paid','rider_online','eta_minutes')}
        safe_data['rider_assigned'] = data['rider_id'] is not None
        response = {'name': 'get_order_snapshot', 'response': {'order': safe_data}}
        if call.get('id'):
            response['id'] = call['id']
        contents += [content, {'role': 'user', 'parts': [{'functionResponse': response}]}]
        second = await client.post(url, headers=headers, json={'contents': contents, 'tools': tools,
            'toolConfig': {'functionCallingConfig': {'mode': 'NONE'}},
            'generationConfig': {'responseMimeType': 'application/json', 'responseSchema': {
                'type': 'OBJECT', 'properties': {'intent': {'type': 'STRING', 'enum': ['status','eta','location','delay']}},
                'required': ['intent']}}})
        second.raise_for_status()
        text = ''.join(p.get('text', '') for p in second.json()['candidates'][0]['content']['parts'])
        intent = json.loads(text)['intent']
        return intent if intent in {'status','eta','location','delay'} else None


def fallback_intent(question):
    q = question.lower()
    if any(x in q for x in ('delay','late','why','stuck')):
        return 'delay'
    if any(x in q for x in ('eta','how long','when','arrival')):
        return 'eta'
    if any(x in q for x in ('where','location','position')):
        return 'location'
    return 'status'


def render_answer(data, intent):
    reason, answer = explain(data)
    if intent == 'eta':
        if data['eta_minutes'] is None:
            answer += ' A reliable travel-time estimate is not available yet.'
        elif data['status'] == 'DELIVERED':
            answer = 'Your order is marked delivered.'
    elif intent == 'location' and data.get('rider_location'):
        location = data['rider_location']
        answer += f" Latest rider position: {location['lat']:.5f}, {location['lng']:.5f}."
    return reason, answer


@router.post('/ask')
async def ask(body: SupportAsk, request: Request, actor: Actor = Depends(get_current_actor)):
    data = await snapshot(request.app.state.db, request.app.state.redis, body.order_id, actor)
    intent = None
    try:
        intent = await model_tool_call(body.question, body.order_id, data)
    except Exception as exc:
        logger.warning('Support model unavailable (%s); grounded fallback used', type(exc).__name__)
    used_model = intent is not None
    intent = intent or fallback_intent(body.question)
    reason, answer = render_answer(data, intent)
    return {'answer': answer, 'delay_reason': reason, 'reason': reason, 'intent': intent,
            'order_id': str(body.order_id), 'status': data['status'],
            'eta_seconds': data['eta_seconds'], 'eta_minutes': data['eta_minutes'],
            'source': 'gemini_tool_grounded' if used_model else 'deterministic_tool_grounded',
            'tools_used': ['get_order_snapshot']}
