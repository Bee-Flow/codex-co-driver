import sys, json

sys.path[:0] = [".", "deps", "upstream/UncommonRoute", "J1/router"]
from partitions import examples, normalize
from sentence_transformers import SentenceTransformer
from uncommon_route.signals.embedding import EmbeddingSignal, _extract_agent_state
from uncommon_route.signals.metadata import MetadataSignal
from setfit import SetFitModel, Trainer, TrainingArguments
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
import semantic8i as m
import numpy as np, torch

torch.set_num_threads(3)
torch.manual_seed(831)
train, cal, val = [examples(p) for p in ["train", "cal", "val"]]
allrows = train + cal + val
assert len(set(normalize(t) for g, l, t, h, f in allrows)) == len(allrows)
texts = [m.clean(t) for g, l, t, h, f in allrows]
a = len(train)
b = a + len(cal)


def test(model, name):
    z = model.encode(texts, normalize_embeddings=True)
    np.save(name + ".npy", z[:a])
    for j in (0, 1):
        y = np.array([r[j] for r in allrows])
        x = m.normalize(z - z[:a].mean(0))
        clf = LogisticRegression(C=8, class_weight="balanced").fit(x[:a], y[:a])
        q = clf.decision_function(x)
        temp = min(
            [0.35, 0.5, 0.75, 1, 1.5, 2],
            key=lambda t: log_loss(y[a:b], m.softmax(q[a:b] / t), labels=clf.classes_),
        )
        p = m.softmax(q[b:] / temp)
        hit = clf.classes_[p.argmax(1)] == y[b:]
        print(
            name, j, hit.sum(), len(hit), temp, log_loss(y[b:], p, labels=clf.classes_)
        )
        if j:
            base = clf.classes_[p.argmax(1)]
    return base


model = SentenceTransformer("bge", local_files_only=True)
base = test(model, "frozen")
tiers = "S_DA"
json.dump([tiers.index(r[1]) for r in train], open("labels.json", "w"))
knn = EmbeddingSignal(
    "frozen.npy", "labels.json", model_name="bge", use_classifier=False
)
assert knn._classifier is None and knn._embed_fn
meta = MetadataSignal()


def vote(t, h, f):
    msgs = [dict(role="user", content=m.clean(x)) for x in [h, t] if x]
    if f:
        msgs.append(dict(role="tool", content="check failed"))
    state = _extract_agent_state(msgs)
    return [s.predict(dict(messages=msgs)) for s in (meta, knn)], state


print("probe", vote(train[0][2], "Check the title.", True))
votes = [vote(t, h, f)[0] for _, _, t, h, f in val]
for i in [0, 1]:
    choices = [tiers[v[i].tier_id] if v[i].tier_id != None else None for v in votes]
    alt = [
        c if c and v[i].confidence >= 0.65 else p
        for c, v, p in zip(choices, votes, base)
    ]
    print(
        "metadata knn"[9 * i : 9 * i + 8],
        len(choices),
        sum(c != None for c in choices),
        sum(c == r[1] for c, r in zip(choices, val)),
        sum(alt != base),
        sum(c == r[1] for c, r in zip(alt, val)),
    )
args = TrainingArguments(
    output_dir="tmp/trial",
    max_steps=12,
    batch_size=8,
    seed=831,
    save_strategy="no",
    report_to="none",
    show_progress_bar=False,
)
trainer = Trainer(
    model=SetFitModel(model_body=model, model_head=LogisticRegression()), args=args
)
trainer.train_embeddings(texts[:a], [tiers.index(r[1]) for r in train])
model.save_pretrained("tuned", create_model_card=False)
test(model, "contrast")
