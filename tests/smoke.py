"""Run against the local API (MODE=local) or the deployed APIM (MODE=gateway)."""
import os, json, urllib.request, urllib.error
mode=os.getenv('MODE','local')
assert mode in ('local','gateway')
base=os.environ['API_BASE_URL'].rstrip('/')
key=os.environ['API_KEY']
header='X-Backend-Key' if mode=='local' else 'Ocp-Apim-Subscription-Key'
def get(path, headers=None, status=200, target=base):
    req=urllib.request.Request(target.rstrip('/')+path, headers=headers if headers is not None else {header:key})
    try:
        with urllib.request.urlopen(req,timeout=60) as response:
            code,body=response.status,response.read()
    except urllib.error.HTTPError as error:
        code,body=error.code,error.read()
    assert code==status,(path,code,status,body[:300])
    return json.loads(body) if code==200 else None
get('/customers',{},401)
get('/customers',{header:'wrong-key'},401)
clients=get('/customers?q=contoso'); assert len(clients)==1 and clients[0]['id']=='C001'
assert get('/customers/C001')['name']=='Contoso'
assert get('/customers/C001/revenue')['revenue']==1240000
orders=get('/customers/C001/orders'); assert len(orders)==4 and sum(o['status']=='delayed' for o in orders)==3
assert len(get('/orders/delayed'))==3
assert sum(i['amount'] for i in get('/invoices/unpaid?customerId=C001'))==86500
assert len(get('/products/stock?outOfStock=true'))==2
get('/customers/UNKNOWN',status=404)
get('/customers/UNKNOWN/orders',status=404)
get('/customers/UNKNOWN/revenue',status=404)
get('/invoices/unpaid?customerId=UNKNOWN',status=404)
assert get('/customers?q=nonexistent')==[]
if mode=='gateway':
    assert 'BACKEND_URL' in os.environ, 'Set BACKEND_URL for bypass tests'
    get('/customers',{},401,os.environ['BACKEND_URL'])
    get('/customers',{header:key},401,os.environ['BACKEND_URL'])
    # APIM must replace a caller-supplied backend secret, rather than forwarding it.
    assert get('/customers',{header:key,'X-Backend-Key':'wrong'})
print('PASS: business endpoints, invalid keys, unknown customers and applicable bypass checks')
