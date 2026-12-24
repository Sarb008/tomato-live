import asyncio
import hashlib
import hmac
import json
import time
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.locations import RiderLocationUpdate, nearby_online, get_location, location_key
from app.models import Actor, Base, DispatchOffer
from app.orders import OrderCreate, request_fingerprint, replay_order, can_access_order
from app.payments import verify_signature
from app.security import create_access_token, invalid_credentials
from app.state_machine import can_transition
from app.support import explain
from app.tracking import distance_km

STATES = ['PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED','UNKNOWN']
LEGAL = {('PLACED','ACCEPTED'),('PLACED','CANCELLED'),('ACCEPTED','READY'),('ACCEPTED','CANCELLED'),('READY','PICKED_UP'),('PICKED_UP','DELIVERED')}

@pytest.mark.parametrize('a,b', [(a,b) for a in STATES for b in STATES])
def test_transitions(a,b):
    assert can_transition(a,b) == ((a,b) in LEGAL)

@pytest.mark.parametrize('field,value,ok', [('lat',85.05112878,True),('lat',90,False),('lng',180,True),('lng',-181,False),('heading',0,True),('heading',360,False),('speed',0,True),('speed',151,False)])
def test_location_bounds(field,value,ok):
    data = dict(lat=12,lng=80,speed=20,heading=90); data[field]=value
    if ok: RiderLocationUpdate(**data)
    else:
        with pytest.raises(ValidationError): RiderLocationUpdate(**data)


def test_fingerprint_and_replay():
    rid = uuid4()
    a = OrderCreate(restaurant_id=rid,total='499.0')
    b = OrderCreate(restaurant_id=rid,total='499.00')
    c = OrderCreate(restaurant_id=rid,total='500')
    assert request_fingerprint(a)==request_fingerprint(b)!=request_fingerprint(c)
    order=SimpleNamespace(id=uuid4(),customer_id=uuid4(),restaurant_id=rid,rider_id=None,
                          status='PLACED',total=Decimal('499'),paid=False,delivery_lat=12,delivery_lng=80,request_hash=request_fingerprint(a))
    res=Response(status_code=201)
    assert replay_order(order,request_fingerprint(b),res)['id']==str(order.id)
    assert res.status_code==200
    with pytest.raises(HTTPException) as exc: replay_order(order,request_fingerprint(c),res)
    assert exc.value.status_code==409
    assert can_access_order(SimpleNamespace(role='customer',id=order.customer_id),order)
    assert not can_access_order(SimpleNamespace(role='customer',id=uuid4()),order)


def test_hmac(monkeypatch):
    monkeypatch.setenv('PAYMENT_WEBHOOK_SECRET','test-secret')
    raw=b'{"amount":499}'; timestamp=str(int(time.time()))
    digest=hmac.new(b'test-secret',timestamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
    header=f't={timestamp},v1={digest}'
    verify_signature(raw,header)
    for body,sig in [(raw,None),(b'{"amount": 499}',header),(raw,'t=1,v1='+digest),(raw,'junk')]:
        with pytest.raises(HTTPException) as exc: verify_signature(body,sig)
        assert exc.value.status_code==401


def test_token(monkeypatch):
    secret='a'*64; monkeypatch.setenv('JWT_SECRET',secret)
    actor=Actor(id=uuid4(),role='rider',capacity=2)
    token=create_access_token(actor)
    claims=jwt.decode(token,secret,algorithms=['HS256'],audience='tomato-live-api',issuer='tomato-live')
    assert claims['sub']==str(actor.id) and claims['role']=='rider'
    with pytest.raises(jwt.InvalidTokenError): jwt.decode(token,'b'*64,algorithms=['HS256'],audience='tomato-live-api')
    assert invalid_credentials().status_code==401


def test_postgres_ddl():
    dialect=postgresql.dialect()
    for table in Base.metadata.sorted_tables:
        assert 'CREATE TABLE' in str(CreateTable(table).compile(dialect=dialect))
    indexes={i.name:str(CreateIndex(i).compile(dialect=dialect)) for i in DispatchOffer.__table__.indexes}
    assert "WHERE status = 'PENDING'" in indexes['uq_offer_pending_order']
    assert "WHERE status = 'ACCEPTED'" in indexes['uq_offer_accepted_order']


def test_online_filter():
    a,b,c=uuid4(),uuid4(),uuid4()
    data={location_key(a):json.dumps({'timestamp':time.time()}),location_key(b):json.dumps({'timestamp':time.time()-61})}
    class RedisDouble:
        async def geosearch(self,*args,**kwargs): return [str(a),str(b),str(c)]
        async def mget(self,keys): return [data.get(k) for k in keys]
        async def get(self,key): return data.get(key)
    async def run():
        r=RedisDouble()
        assert await nearby_online(r,12,80,5)==[a]
        assert await get_location(r,a) is not None
        assert await get_location(r,b) is None
    asyncio.run(run())

@pytest.mark.parametrize('state,paid,rider,online,reason', [('PLACED',False,None,False,'payment_pending'),('PLACED',True,None,False,'restaurant_acceptance'),('ACCEPTED',True,None,False,'restaurant_preparation'),('READY',True,None,False,'rider_assignment'),('READY',True,'id',False,'rider_location_unavailable'),('READY',True,'id',True,'rider_to_restaurant'),('PICKED_UP',True,'id',True,'in_transit'),('DELIVERED',True,'id',False,'delivered'),('CANCELLED',False,None,False,'cancelled')])
def test_support_reasons(state,paid,rider,online,reason):
    assert explain(dict(status=state,paid=paid,rider_id=rider,rider_online=online,eta_minutes=None))[0]==reason


def test_distance():
    assert distance_km(0,0,0,0)==0
    assert 111 < distance_km(0,0,0,1) < 112
