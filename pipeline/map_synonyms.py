"""Build step: map Jan Aushadhi ingredient names that do not occur in the brand vocabulary to the brand vocabulary name of the
same active moiety (frontier model, then deterministic check that the target exists). Output: pipeline/salt_synonyms.json"""
import json, sys, os, anthropic
gap = json.load(open(sys.argv[1])); out = sys.argv[2]
client = anthropic.Anthropic()
P = """Below are (A) ingredient names from a government generic medicine list and (B) the vocabulary of ingredient names used in a brand database (already normalised: lowercase, salt-form words removed, British->US spellings).
For every name in A, give the name in B that is the SAME active ingredient (same molecule and moiety, so the same strength means the same dose), or null if none is. Do not map to a related but different molecule (e.g. levocetirizine is not cetirizine, s amlodipine is not amlodipine, esomeprazole is not omeprazole). Spelling variants, salt/ester-free names and synonyms (clavulanate = clavulanic acid, vitamin b12 = cyanocobalamin only if the same compound) count as the same.
Reply with a JSON object {A_name: B_name_or_null} only.
A: %s
B: %s"""
msg = client.messages.create(model=os.environ.get("BUILD_MODEL", "claude-opus-5-5"), max_tokens=16000,
                             messages=[{"role": "user", "content": P % (json.dumps(gap["gap"]), json.dumps(gap["vocab"]))}])
t = "".join(b.text for b in msg.content if b.type == "text"); t = t[t.index("{"): t.rindex("}") + 1]
m = {k: v for k, v in json.loads(t).items() if v and v in set(gap["vocab"]) and k != v}
json.dump(m, open(out, "w"), indent=1, sort_keys=True)
print(len(m), "mapped of", len(gap["gap"]))
