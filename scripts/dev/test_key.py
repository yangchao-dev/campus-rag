import os, json, urllib.request, urllib.error, time

key = None
for line in open(".env", encoding="utf-8"):
    line = line.strip()
    if line.startswith("LLM_API_KEY="):
        key = line.split("=", 1)[1].strip()
print("key prefix:", (key or "")[:8] + "..." + (key or "")[-4:], "len=", len(key or ""))

body = json.dumps({
    "model": "deepseek-v4-flash",
    "messages": [{"role": "user", "content": "只回复两个字：可用"}],
    "temperature": 0.1,
    "max_tokens": 32,
    "stream": False,
}).encode()

req = urllib.request.Request(
    "https://api.deepseek.com/chat/completions",
    data=body,
    headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    method="POST",
)
t0 = time.time()
try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode())
    print("HTTP OK, %.2fs" % (time.time() - t0))
    print("model:", data.get("model"))
    print("content:", data["choices"][0]["message"]["content"])
    print("usage:", data.get("usage"))
except urllib.error.HTTPError as e:
    print("HTTPError", e.code)
    print(e.read().decode()[:800])
except Exception as e:
    print("ERR", type(e).__name__, e)
