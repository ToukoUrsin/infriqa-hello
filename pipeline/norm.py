"""Normalisation helpers shared by the data pipeline and the app (pure functions, no I/O)."""
import re

SALT_SUFFIXES = [
    "hydrochloride", "hcl", "hydrobromide", "sodium", "potassium", "calcium", "magnesium", "besylate", "besilate",
    "maleate", "succinate", "tartrate", "fumarate", "mesylate", "mesilate", "citrate", "phosphate", "sulphate", "sulfate",
    "acetate", "bitartrate", "dihydrate", "monohydrate", "trihydrate", "hemihydrate", "anhydrous", "ip", "bp", "usp",
    "disodium", "dipropionate", "propionate", "valerate", "furoate", "bromide", "chloride", "hyclate", "lactate",
    "gluconate", "trometamol", "tromethamine", "olamine", "medoxomil", "axetil", "proxetil", "pivoxil", "estolate", "stearate", "oxalate",
]
# ester/salt words that never change which product it is here (oral cefuroxime is always the axetil ester, olmesartan always
# medoxomil, ...); the dosage form keeps oral and injectable salts apart. Nothing is protected from stripping.
KEEP = set()

SPELLING = [
    (r"amoxycillin", "amoxicillin"), (r"cephalexin", "cefalexin"), (r"sulphamethoxazole", "sulfamethoxazole"),
    (r"frusemide", "furosemide"), (r"glibenclamide", "glyburide"), (r"salbutamol", "albuterol"),
    (r"levosalbutamol", "levalbuterol"), (r"paracetamol", "acetaminophen"), (r"acetylsalicylic acid", "aspirin"),
    (r"lignocaine", "lidocaine"), (r"adrenaline", "epinephrine"), (r"noradrenaline", "norepinephrine"),
    (r"chlorpheniramine", "chlorphenamine"), (r"rifampicin", "rifampin"), (r"oestradiol", "estradiol"),
    (r"thyroxine", "levothyroxine"), (r"levothyroxine levothyroxine", "levothyroxine"), (r"cholecalciferol", "vitamin d3"),
    (r"methylcobalamin", "methylcobalamin"), (r"ofloxacin", "ofloxacin"), (r"aluminium", "aluminum"),
    (r"sulph", "sulf"), (r"ph(?=en)", "ph"),
]

INORGANIC = {"hydroxide", "oxide", "carbonate", "bicarbonate", "chloride", "citrate", "sulfate", "phosphate", "trisilicate",
             "gluconate", "lactate", "acetate", "iodide", "bromide", "fluoride", "nitrate", "stearate", "aspartate",
             "orotate", "glycinate", "bisglycinate", "picolinate", "ascorbate", "pidolate", "polystyrene sulfonate"}

def canon_salt(name: str) -> str:
    s = name.lower().strip()
    s = s.split("/")[0]                      # 'Paracetamol/Acetaminophen' -> 'paracetamol'
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[^a-z0-9 \-]", " ", s)
    s = s.replace("-", " ")
    for a, b in SPELLING:
        s = re.sub(a, b, s)
    words = [w for w in s.split() if w]
    while len(words) > 1 and words[-1] in SALT_SUFFIXES and words[-1] not in KEEP:
        words.pop()
    # leading counter-ions ("sodium valproate", "potassium clavulanate") are dropped unless what is left is a bare
    # anion ("magnesium hydroxide" stays a molecule)
    while len(words) > 1 and words[0] in SALT_SUFFIXES and words[0] not in KEEP and " ".join(words[1:]) not in INORGANIC:
        words.pop(0)
    if words and words[0] == "dried":
        words.pop(0)
    return " ".join(words)

UNIT_ALIASES = {"mg": "mg", "mcg": "mcg", "µg": "mcg", "ug": "mcg", "gm": "g", "g": "g", "iu": "iu", "%": "%", "%w/w": "%", "%w/v": "%", "%v/v": "%", "ml": "ml", "mg/ml": "mg/ml"}

def canon_strength(raw: str):
    """'500mg' -> (500.0, 'mg'); '30mg/5ml' -> (6.0, 'mg/ml'); '1.16% w/w' -> (1.16, '%'). None if unparseable."""
    if raw is None:
        return None
    s = raw.lower().replace(" ", "").replace(",", "").replace("per", "/")
    m = re.match(r"^([0-9]*\.?[0-9]+)(mg|mcg|µg|ug|gm|g|iu|au|%w/w|%w/v|%v/v|%|ml)(?:/([0-9]*\.?[0-9]*)(ml|g|gm|tab|cap|dose|puff|drop))?", s)
    if not m:
        return None
    val = float(m.group(1)); unit = UNIT_ALIASES.get(m.group(2), m.group(2))
    if unit == "g": val, unit = val * 1000, "mg"
    if unit == "mcg" and val >= 1000: val, unit = val / 1000, "mg"
    if m.group(4):
        per = float(m.group(3) or 1)
        if unit == "%": return (round(val, 4), "%")
        if per == 0: return None
        val = val / per
        unit = f"{unit}/{'ml' if m.group(4)=='ml' else ('g' if m.group(4) in ('g','gm') else m.group(4))}"
    return (round(val, 4), unit)

def strength_key(v):
    return None if v is None else f"{v[0]:g}{v[1]}"

FORM_FAMILIES = [
    ("tablet", r"\btab(let)?s?\b|\bcaplets?\b"), ("capsule", r"\bcap(sule)?s?\b|\bsoftgels?\b"),
    ("syrup", r"\bsyrups?\b|\bsuspensions?\b|\boral (liquid|solution)\b|\belixir\b|\blinctus\b|\bdry syrup\b"),
    ("drops", r"\bdrops?\b"), ("injection", r"\binjections?\b|\binfusion\b|\bvials?\b|\bampoules?\b"),
    ("cream", r"\bcreams?\b"), ("ointment", r"\bointments?\b"), ("gel", r"\bgels?\b"), ("lotion", r"\blotions?\b"),
    ("inhaler", r"\binhalers?\b|\brotacaps?\b|\brespules?\b|\bnebuli[sz]er\b|\btranshaler\b"),
    ("powder", r"\bpowders?\b|\bsachets?\b|\bgranules?\b"), ("spray", r"\bsprays?\b"),
]

def form_family(text: str):
    t = (text or "").lower()
    for fam, rx in FORM_FAMILIES:
        if re.search(rx, t):
            return fam
    return None

DISPERSIBLE = r"\bdispersible\b|\bdt\b|\bmd\b|mouth dissolving|orally disintegrating|\bodt\b|\bchewable\b|\bmelt\b"

def form_variant(text: str, base):
    """Dispersible / mouth-dissolving / chewable tablets are a different dosage form from conventional tablets."""
    if base == "tablet" and re.search(DISPERSIBLE, (text or "").lower().replace("-", " ")):
        return "tablet-dispersible"
    return base

def release_class(text: str) -> str:
    t = " " + (text or "").lower().replace("-", " ") + " "
    if re.search(r"\b(sr|er|xr|xl|cr|pr|mr|od|la|cd|dsr)\b|sustained|extended|prolonged|controlled|modified|slow release|once daily", t):
        return "modified"
    if re.search(r"\b(ec|dr|gr)\b|gastro resistant|enteric|delayed", t):
        return "delayed"
    return "plain"
