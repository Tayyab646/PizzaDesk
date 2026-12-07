"""Offline, sparse English and Roman Urdu question embeddings for pizza-shop FAQs."""
from collections import Counter
import json
import math
import re

VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS faq_vectors(
 faq INTEGER PRIMARY KEY REFERENCES shop_faqs(id) ON DELETE CASCADE,
 version INTEGER NOT NULL, vector TEXT NOT NULL);
"""

# Map common Roman Urdu spellings and commerce terms to shared feature dimensions.
GROUPS = {
    "delivery": "delivery deliver dilevery delivry",
    "cost": "fee fees cost costs charges charge kharcha kharch kharchaay kharche qeemat keemat qimat price rate",
    "pay": "payment adaigi adaigee",  # multi-word expressions are handled below
    "method": "tareeqa tariqa tareeka tareeqe tareeqay tariqe tarike options methods method ways",
    "amount": "kitni kitne kitna kitny kitnay kitniy",
    "large": "large bara bada bari badi",
    "small": "small chota chhota choti chhoti",
    "opening": "khulta khulti khultay open opens opening",
    "closing": "band close closes closing",
    "negative": "not never nahi nahin nhi nai",
    "minimum": "minimum kamazkam",
    "flavor": "flavor flavour flavors flavours",
    "friday": "jumma juma friday",
}
ALIASES = {word:key for key, words in GROUPS.items() for word in words.split()}
FILLER = set("aap ap aapki apki ki ka ke k ko ky hai hain hy hen ha hoti hota hote hotay kya kia please plz mujhe mujhy bata batayein batain dein ji the a an is are does do you your what which in mein main for of it".split())
INTENTS = {"delivery","cost","pay","method","amount","opening","closing","minimum"}


def encode(text):
    text = " ".join(re.findall(r"[a-z0-9]+", text.casefold()))
    text = re.sub(r"\bpaise (?:dene|denay)\b", "payment", text)
    text = re.sub(r"\b(?:payment|adaigi) (?:kaise|kesay|kese) (?:karun|karon|karein)\b", "payment method", text)
    text = re.sub(r"\bkam (?:az|se) kam\b", "minimum", text)
    text = re.sub(r"\bhow much (?:do you |does it )?charge\b", "amount cost", text)
    text = re.sub(r"\bhow much\b", "amount", text)
    text = re.sub(r"\bhow (?:can|do) i pay\b", "payment method", text)
    text = re.sub(r"\bpayment (methods|options) (?:do you )?(?:accept|support)\b", "payment method", text)
    text = re.sub(r"\bwhat time\b|\bkis waqt\b|\bkitne baj[ae]y?\b", "time", text)
    # Direction carries meaning: retain 'to' outside delivery destination phrases.
    text = re.sub(r"\bdelivery to\b", "delivery in", text)
    tokens = [ALIASES.get(w,w) for w in text.split() if w not in FILLER]
    vec = Counter("word:"+t for t in tokens)
    for t in tokens:
        for i in range(len(t)-2):
            vec["tri:"+t[i:i+3]] += 0.12
    length = math.sqrt(sum(x*x for x in vec.values())) or 1
    return {k:v/length for k,v in vec.items()}


def english_query(text):
    words = set(re.findall(r"[a-z]+", text.casefold()))
    return not words.intersection({"kya","kia","ki","ka","ke","k","hai","hain","mein","kitne","kitni","kitna","batao","hy"}) and bool(words.intersection({"what","how","which","is","are","do","does","can","you","in","the","for","fee","fees","hours","price","please","methods"}))


def index(c, row):
    c.execute("INSERT OR REPLACE INTO faq_vectors VALUES(?,?,?)",
              (row["id"], VERSION, json.dumps(encode(row["question"]))))


def backfill(c):
    for r in c.execute("""SELECT f.id,f.question FROM shop_faqs f LEFT JOIN faq_vectors v
                       ON v.faq=f.id WHERE v.version IS NULL OR v.version<>?""",(VERSION,)).fetchall():
        index(c,r)


def match(c,shop,question,normalized):
    exact=c.execute("SELECT id,answer FROM shop_faqs WHERE owner=? AND normalized=?",(shop,normalized)).fetchone()
    if exact:
        return exact, "Exact FAQ"
    query=encode(question)
    words={k[5:] for k in query if k.startswith("word:")}
    if not words.intersection(INTENTS):
        return None
    ranked=[]
    for row in c.execute("""SELECT f.id,f.answer,v.vector FROM shop_faqs f JOIN faq_vectors v ON v.faq=f.id
                          WHERE f.owner=? AND v.version=?""",(shop,VERSION)):
        vector=json.loads(row["vector"])
        stored={k[5:] for k in vector if k.startswith("word:")}
        # Preserve every content term except the redundant amount word in cost questions.
        optional={"amount"} if "cost" in words & stored else set()
        if words-optional != stored-optional:
            continue
        score=sum(weight*vector.get(k,0) for k,weight in query.items())
        if score>=0.80:
            ranked.append((score,row))
    ranked.sort(key=lambda pair:pair[0],reverse=True)
    if ranked:
        score,row=ranked[0]
        if all(other["answer"]==row["answer"] or score-s>0.08 for s,other in ranked[1:]):
            return row,f"Local bilingual embedding · cosine {score:.2f}"
    return None
