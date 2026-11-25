import json, urllib.request, time
key = None
for line in open(".env", encoding="utf-8"):
    line = line.strip()
    if line.startswith("LLM_API_KEY="):
        key = line.split("=", 1)[1].strip()

body = json.dumps({
    "model": "deepseek-v4-flash",
    "messages": [{"role": "user", "content": "只回复两个字：可用"}],
    "max_tokens": 16, "stream": False,
}).encode()
req = urllib.request.Request(
    "https://api.deepseek.com/chat/completions", data=body,
    headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
t0 = time.time()
try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        d = json.loads(resp.read().decode())
    print(f"HTTP OK  {time.time()-t0:.1f}s  model={d.get('model')}")
    print("reply:", d["choices"][0]["message"]["content"])
    print("usage:", d.get("usage"))
except urllib.error.HTTPError as e:
    print("HTTPError", e.code, e.read().decode()[:300])
