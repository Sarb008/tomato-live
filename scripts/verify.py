"""Real integration/race checks. Run against a fresh disposable evaluation database.
Existing online riders near test coordinates may interfere; use an isolated stack.
"""
import argparse
import asyncio
import json
import time
from uuid import uuid4

import httpx
from simulate import create_actors, headers, make_ready, payment


async def check(base):
    async with httpx.AsyncClient(base_url=base,timeout=15) as c:
        async def expect(method,path,code,**kw):
            r=await c.request(method,path,**kw)
            assert r.status_code in ((code,) if isinstance(code,int) else code), (method,path,r.status_code,r.text[:200])
            return r
        await expect('GET','/health',200); await expect('GET','/ready',200)
        a=await create_actors(c,2,2,1,lat=12.50,lng=80.10); rider,backup=a['riders']; customer,other=a['customers']; restaurant=a['restaurants'][0]
        rh=headers(rider); ch=headers(customer); rest=headers(restaurant)
        await expect('GET','/api/me',401); await expect('GET','/api/me',200,headers=ch)
        tampered=customer['token'].split('.'); sig=tampered[2]; tampered[2]=('A' if sig[0]!='A' else 'B')+sig[1:]
        await expect('GET','/api/me',401,headers={'Authorization':'Bearer '+'.'.join(tampered)})
        body={'restaurant_id':restaurant['id'],'total':499}; key=str(uuid4()); ih={**ch,'Idempotency-Key':key}
        replies=await asyncio.gather(*(expect('POST','/api/orders',(200,201),headers=ih,json=body) for _ in range(12)))
        assert len({r.json()['id'] for r in replies})==1 and sum(r.status_code==201 for r in replies)==1
        order=replies[0].json(); oid=order['id']; path=f'/api/orders/{oid}/status'
        print('PASS: 12-way order creation race, one insert')
        await expect('POST','/api/orders',409,headers=ih,json={**body,'total':500})
        await expect('GET',f'/api/orders/{oid}',403,headers=headers(other))
        await expect('POST',path,409,headers=rest,json={'status':'ACCEPTED'})
        raw,sig=payment(order); await expect('POST','/api/payments/webhook',401,content=raw)
        payment_res=await asyncio.gather(*(expect('POST','/api/payments/webhook',200,content=raw,headers=sig) for _ in range(8)))
        assert sum(r.json()['processed'] for r in payment_res)==1
        print('PASS: payment gate, signature rejection, eight-way webhook replay')
        res=await asyncio.gather(*(expect('POST',path,(200,409),headers=rest,json={'status':'ACCEPTED'}) for _ in range(6)))
        assert sum(r.status_code==200 for r in res)==1
        await expect('POST',path,200,headers=rest,json={'status':'READY'})
        order2=await make_ready(c,other,restaurant)
        await expect('POST',f'/api/riders/{rider["id"]}/location',403,headers=ch,json={'lat':12.50,'lng':80.10})
        await expect('POST',f'/api/riders/{rider["id"]}/location',422,headers=rh,json={'lat':90,'lng':80.10})
        async def ping():
            await expect('POST',f'/api/riders/{rider["id"]}/location',200,headers=rh,json={'lat':12.50,'lng':80.10,'heading':0,'speed':25})
        async def wait_offer():
            for _ in range(40):
                await ping(); offers=(await expect('GET',f'/api/riders/{rider["id"]}/offers',200,headers=rh)).json()['offers']
                if offers: return offers
                await asyncio.sleep(.5)
            raise AssertionError('No offer received')
        offers=await wait_offer(); assert len(offers)==1
        offer=offers[0]; assigned=offer['order_id']; accept=f'/api/riders/{rider["id"]}/offers/{offer["offer_id"]}/accept'
        result=await asyncio.gather(*(expect('POST',accept,200,headers=rh) for _ in range(8)))
        assert all(x.json()['order_id']==assigned for x in result)
        await asyncio.sleep(3)
        assert not (await expect('GET',f'/api/riders/{rider["id"]}/offers',200,headers=rh)).json()['offers']
        print('PASS: concurrent acceptance retries and capacity-one reservation')
        owner=customer if assigned==oid else other
        async with c.stream('GET',f'/api/orders/{assigned}/track',headers=headers(owner)) as stream:
            assert stream.status_code==200
            async for line in stream.aiter_lines():
                if line.startswith('data: '):
                    data=json.loads(line[6:]); assert data['rider_id']==rider['id'] and data['eta_seconds'] is not None; break
            else: raise AssertionError('No SSE snapshot')
        support=(await expect('POST','/api/support/ask',200,headers=headers(owner),json={'order_id':assigned,'question':'Where is my order?'})).json()
        assert support['order_id']==assigned and support['delay_reason']=='rider_to_restaurant'
        for status in ('PICKED_UP','DELIVERED'):
            await expect('POST',f'/api/orders/{assigned}/status',200,headers=rh,json={'status':status})
        second=(await wait_offer())[0]; assert second['order_id']!=assigned
        print('PASS: tracking snapshot, grounded support, capacity released on delivery')
        # Expiry and fallback: keep rider online, never accept this offer.
        await expect('POST',f'/api/riders/{backup["id"]}/location',200,headers=headers(backup),json={'lat':12.501,'lng':80.10})
        deadline=time.monotonic()+33
        while time.monotonic()<deadline: await ping(); await asyncio.sleep(4)
        await expect('POST',f'/api/riders/{rider["id"]}/offers/{second["offer_id"]}/accept',409,headers=rh)
        for _ in range(20):
            fallback=(await expect('GET',f'/api/riders/{backup["id"]}/offers',200,headers=headers(backup))).json()['offers']
            if fallback: break
            await asyncio.sleep(.5)
        assert fallback and fallback[0]['order_id']==second['order_id']
        await expect('POST',f'/api/riders/{backup["id"]}/offers/{fallback[0]["offer_id"]}/accept',200,headers=headers(backup))
        print('PASS: late acceptance rejected; offer advanced to backup rider')
        print('ALL INTEGRATION CHECKS PASSED')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--base',default='http://localhost:8000');args=p.parse_args();asyncio.run(check(args.base.rstrip('/')))
