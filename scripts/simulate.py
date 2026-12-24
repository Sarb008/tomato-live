"""Run a real HTTP workload against an evaluation-mode Tomato Live deployment.
python scripts/simulate.py --base http://localhost:8000 --orders 200 --riders 100
No tokens or secrets are printed. Creates disposable actors and orders in the target DB.
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import math
import os
import statistics
import time
from collections import Counter
from uuid import uuid4

import httpx


def headers(actor):
    return {'Authorization': 'Bearer '+actor['token']}


def payment(order, event_id=None, amount=None):
    raw = json.dumps({'id': event_id or str(uuid4()), 'type': 'payment.succeeded',
                      'data': {'order_id': order['id'], 'amount': order['total'] if amount is None else amount}},
                     separators=(',', ':')).encode()
    stamp = str(int(time.time()))
    secret = os.getenv('PAYMENT_WEBHOOK_SECRET', 'whsec_aiopen_r2_test').encode()
    sig = hmac.new(secret, stamp.encode()+b'.'+raw, hashlib.sha256).hexdigest()
    return raw, {'X-Signature': f't={stamp},v1={sig}', 'Content-Type': 'application/json'}


async def create_actors(client, riders, customers, capacity=2, restaurants=1, lat=12.83, lng=80.22):
    r = await client.post('/api/eval/actors', json={'riders':riders,'restaurants':restaurants,
        'customers':customers,'near':{'lat':lat,'lng':lng},'rider_capacity':capacity})
    r.raise_for_status(); return r.json()


async def make_ready(client, customer, restaurant, key=None):
    res=await client.post('/api/orders',headers={**headers(customer),'Idempotency-Key':key or str(uuid4())},
        json={'restaurant_id':restaurant['id'],'total':499,'delivery_lat':customer.get('lat',12.835),'delivery_lng':customer.get('lng',80.225)})
    res.raise_for_status(); order=res.json()
    raw,sig=payment(order)
    res=await client.post('/api/payments/webhook',content=raw,headers=sig); res.raise_for_status()
    for state in ('ACCEPTED','READY'):
        res=await client.post(f'/api/orders/{order["id"]}/status',headers=headers(restaurant),json={'status':state})
        res.raise_for_status()
    return order


async def run(args):
    limits=httpx.Limits(max_connections=100,max_keepalive_connections=60)
    async with httpx.AsyncClient(base_url=args.base.rstrip('/'),timeout=20,limits=limits) as client:
        actors=await create_actors(client,args.riders,args.orders,2,min(10,args.orders),lat=13.02,lng=80.22)
        riders=actors['riders']; customers=actors['customers']; restaurants=actors['restaurants']
        for customer in customers: customer.update(lat=13.025,lng=80.225)
        stop=asyncio.Event(); failures=Counter(); finished=set(); ready_at={}; assignment_latency=[]; seen=set()
        start=time.monotonic(); sem=asyncio.Semaphore(35)
        async def ping(i,rider):
            phase=0
            while not stop.is_set():
                lat=13.02+0.009*math.sin(i+phase*.1); lng=80.22+0.009*math.cos(i+phase*.1)
                try:
                    res=await client.post(f'/api/riders/{rider["id"]}/location',headers=headers(rider),json={'lat':lat,'lng':lng,'speed':25,'heading':(phase*10)%360})
                    res.raise_for_status()
                except Exception as exc: failures['ping_'+type(exc).__name__]+=1
                phase+=1
                await asyncio.sleep(5)
        async def ride(rider):
            while not stop.is_set():
                try:
                    res=await client.get(f'/api/riders/{rider["id"]}/offers',headers=headers(rider));res.raise_for_status()
                    for offer in res.json()['offers']:
                        res=await client.post(f'/api/riders/{rider["id"]}/offers/{offer["offer_id"]}/accept',headers=headers(rider))
                        if res.status_code==409: continue
                        res.raise_for_status(); oid=offer['order_id']
                        if oid in seen: failures['duplicate_assignment']+=1
                        seen.add(oid)
                        if oid in ready_at: assignment_latency.append(time.monotonic()-ready_at[oid])
                        for status in ('PICKED_UP','DELIVERED'):
                            res=await client.post(f'/api/orders/{oid}/status',headers=headers(rider),json={'status':status});res.raise_for_status()
                        finished.add(oid)
                except Exception as exc: failures['rider_'+type(exc).__name__]+=1
                await asyncio.sleep(.5)
        async def submit(i):
            async with sem:
                try:
                    order=await make_ready(client,customers[i],restaurants[i%len(restaurants)])
                    ready_at[order['id']]=time.monotonic()
                except Exception as exc: failures['order_'+type(exc).__name__]+=1
        pings=[asyncio.create_task(ping(i,r)) for i,r in enumerate(riders)]
        await asyncio.sleep(1)
        consumers=[asyncio.create_task(ride(r)) for r in riders]
        try:
            await asyncio.gather(*(submit(i) for i in range(args.orders)))
            while len(finished)<len(ready_at) and time.monotonic()-start<args.seconds:
                await asyncio.sleep(1)
        finally:
            stop.set()
            for task in pings+consumers: task.cancel()
            await asyncio.gather(*(pings+consumers),return_exceptions=True)
        result={'requested_orders':args.orders,'riders':args.riders,'ready_orders':len(ready_at),
                'delivered':len(set(ready_at)&finished),'elapsed_seconds':round(time.monotonic()-start,2),
                'assignment_p50_seconds':round(statistics.median(assignment_latency),3) if assignment_latency else None,
                'assignment_p95_seconds':round(sorted(assignment_latency)[math.ceil(.95*len(assignment_latency))-1],3) if assignment_latency else None,
                'failures':dict(failures)}
        print(json.dumps(result,indent=2))
        if result['delivered'] != args.orders or failures: raise SystemExit(1)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--base',default='http://localhost:8000');p.add_argument('--orders',type=int,default=200);p.add_argument('--riders',type=int,default=100);p.add_argument('--seconds',type=int,default=120)
    args=p.parse_args()
    if not (1<=args.orders<=500 and 1<=args.riders<=500): p.error('orders and riders must be 1–500')
    asyncio.run(run(args))
