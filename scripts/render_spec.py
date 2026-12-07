import json, sys
from pathlib import Path
from urllib.parse import urlparse
root = Path(__file__).resolve().parents[1]
url = sys.argv[1].rstrip('/')
parsed = urlparse(url)
if parsed.scheme != 'https' or not parsed.hostname or parsed.query or parsed.fragment or parsed.username or parsed.password or not parsed.path.endswith('/enterprise'):
    raise SystemExit('Expected https://<gateway>/enterprise')
spec = json.loads((root / 'agent/openapi.template.json').read_text())
spec['servers'] = [{'url': url}]
output = root / '.generated/foundry-openapi.json'
output.parent.mkdir(exist_ok=True)
output.write_text(json.dumps(spec, indent=2, ensure_ascii=False)+'\n')
print(output)
