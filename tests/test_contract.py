import json,re,unittest,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ContractTests(unittest.TestCase):
    def test_api_contract(self):
        api=json.loads((ROOT/'apim/openapi.json').read_text())
        agent=json.loads((ROOT/'agent/openapi.template.json').read_text())
        self.assertEqual(api['paths'],agent['paths'])
        code=(ROOT/'src/Enterprise.Api/Program.cs').read_text()
        routes=set(re.findall(r'app\.MapGet\("([^"]+)"',code))-{'/health'}
        self.assertEqual(routes,set(api['paths']))
        ids=[]
        for path, methods in api['paths'].items():
            self.assertEqual(set(methods),{'get'})
            op=methods['get']; ids.append(op['operationId'])
            self.assertRegex(op['operationId'],r'^[A-Za-z_-]+$')
            self.assertEqual(set(re.findall(r'\{([^}]+)\}',path)),{p['name'] for p in op['parameters'] if p['in']=='path' and p['required']})
        self.assertEqual(len(set(ids)),7)
        self.assertEqual(agent['components']['securitySchemes']['apimKey']['name'],'Ocp-Apim-Subscription-Key')
        self.assertEqual(agent['security'],[{'apimKey':[]}])
    def test_dataset(self):
        data=json.loads((ROOT/'src/Enterprise.Api/data.json').read_text())
        customers={c['id']:c for c in data['customers']}
        self.assertEqual(customers['C001']['revenue'],1240000)
        for o in data['orders']+data['invoices']: self.assertIn(o['customerId'],customers)
        self.assertEqual(sum(o['status']=='delayed' and o['customerId']=='C001' for o in data['orders']),3)
        self.assertEqual(sum(i['amount'] for i in data['invoices'] if i['customerId']=='C001' and i['status']=='unpaid'),86500)
        self.assertEqual(sum(p['stock']==0 for p in data['products']),2)
    def test_policy(self):
        policy=ET.parse(ROOT/'apim/policy.xml').getroot()
        headers={h.attrib['name']:h for h in policy.findall('inbound/set-header')}
        self.assertEqual(headers['X-Backend-Key'].attrib['exists-action'],'override')
        self.assertEqual(headers['X-Backend-Key'].findtext('value'),'{{enterprise-backend-key}}')
        self.assertEqual(headers['Ocp-Apim-Subscription-Key'].attrib['exists-action'],'delete')
        self.assertIn('subscriptionRequired: true',(ROOT/'infra/runtime.bicep').read_text())
if __name__=='__main__': unittest.main()
