import os, time, sys
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
sys.path.insert(0, ".")
t0 = time.time()
print("importing sentence_transformers ...", flush=True)
from sentence_transformers import SentenceTransformer
print(f"  ok {time.time()-t0:.1f}s", flush=True)

t1 = time.time()
print("loading BGE-M3 ...", flush=True)
m = SentenceTransformer("BAAI/bge-m3", device="cpu")
print(f"  loaded {time.time()-t1:.1f}s", flush=True)

t2 = time.time()
vecs = m.encode(["测试一句话", "第二句话"] * 8, batch_size=16, show_progress_bar=False)
print(f"encode 16 texts: {time.time()-t2:.1f}s, shape={vecs.shape}", flush=True)
