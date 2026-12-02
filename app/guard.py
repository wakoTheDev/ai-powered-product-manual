"""Product-name guard: stops the model from inventing specs for products that are not in the catalogue.

The index (app/catalogue_index.json, built from the training data by scripts/build_catalogue_index.py) lists every product-name
token and every 'Brand Name 123' style mention that occurs in the catalogue. If the user's question names something that looks like
a product but is not in the index, the app answers with a fixed 'not in the catalogue' message (plus close matches) instead of asking
the model. Questions that name no product go to the model as usual.
"""
import bisect, difflib, json, re
from pathlib import Path

_QTY = re.compile(r"^[\d.,x/\-+]+(mm2?|cm2?|m[23]?|km|kw|kva|kwh|hp|v|vac|vdc|a|ah|hz|l|lt|ltr|ltrs|litres?|bar|kg|g|rpm|w|wp|psi|ml|°c|c|f|%|min|hr|hrs|h|s|kpa|mpa|mbar|ppm|mg|ph|phase|inch|in|ft|gpm|lpm|m3h)?(/[a-z0-9]+)?$", re.I)
_STD = re.compile(r"^(IP|IK|DN|PN|NPT|BSP|BSPT|RS|ISO|DIN|IEC|EN|BS|NEMA|PH|PE|PP|PVC|UPVC|CPVC|HDPE|SDR|ASTM|SANS|KEBS|CE|UL|NPS|SAE|ANSI|AISI|SS|TDS|ORP|MPPT|LTE|GSM|GPRS|USB|LED|LCD|PLC|VFD|AVR|DSE|ATS|AMF|PV|AC|DC|CCTV|GPS|SMS|IOT|WIFI)\d", re.I)
_STD_FULL = re.compile(r"^(2G|3G|4G|5G|4X4|3D|24H|24/7|1PH|3PH|SS304|SS316|AISI304|AISI316)$", re.I)
_UNITISH = re.compile(r"^\d+(\.\d+)?([AaVvWwLlGgMmHhKkFfCcSs]|kW|KW|kw|HP|hp|Hz|HZ|hz|mm|MM|cm|CM|ml|ML|kV|KV|Ah|AH|kg|KG|Kg)$")   # 75A, 12V, 20L, 5kW: units, not names (a product only with a CAPS prefix: M 75A)
_EXCL_PREFIX = {"MOTOR","PUMP","TANK","UNIT","MODEL","SIZE","TYPE","PART","ITEM","AC","DC","IP","DN","PN","PH","HP","KW","KVA","VA","MAX","MIN","UP","ID","OD","NO","NR","QTY","PIN","AND","FOR","USB","PV","LV","HV","MV","TO","AT","OF","IN","ON","BY","AS","IS","IT","OR","IF","SO","BE","OUT","RMS","PF","HZ","UK","USA","EU"}
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/\.\*°%]*")
_UNIT_WORDS = {"kw","hp","mm","cm","m","v","a","l","bar","kg","hz","kva","w","psi","ml","ltr","litres","liters","kwh","amp","amps","volt","volts","pole","poles","phase"}
_GENERIC = {"motor","pump","panel","reducer","adaptor","adapter","coupling","tank","valve","filter","controller","series","type","model","range","kit","meter","switch","generator","tee","elbow","socket","union","plug","cap","bush","bushing","nipple","pipe","fitting","cable","starter","inverter","engine","set"}
_STOP = {"the","a","an","of","for","in","is","are","what","whats","how","does","do","can","and","or","to","with","on","at","be","it","its","price","cost","weigh","weight","specs","spec","details","about"}

def norm(s: str) -> str: return re.sub(r"[^A-Za-z0-9]", "", s).upper()

def _strip(t: str) -> str: return t.strip(".-/*")

def _model_like(t: str) -> bool:
    if not (2 <= len(t) <= 30): return False
    if not (re.search(r"\d", t) and re.search(r"[A-Za-z]", t)): return False
    return not (_QTY.match(t) or _STD.match(t) or _STD_FULL.match(t) or _UNITISH.match(t))

def mentions(text: str, brands: set):
    """-> list of (display token, [normalised variants]) for every product-like mention in `text`."""
    toks = [_strip(t) for t in _TOKEN.findall(text)]
    out = []
    for i, t in enumerate(toks):
        prev = toks[i - 1] if i else ""; nxt = toks[i + 1] if i + 1 < len(toks) else ""
        caps_prefix = re.fullmatch(r"[A-Z]{1,4}", prev) and prev not in _EXCL_PREFIX
        if _model_like(t) or (_UNITISH.match(t) and caps_prefix and t[-1].upper() in "AWLVGM" and not _QTY.match(prev)):
            v = [norm(t)] if _model_like(t) else []
            if re.fullmatch(r"[A-Za-z0-9]{1,6}", prev) and prev.lower() not in _STOP: v.append(norm(prev + t))     # 'DZP -40DT', '500 H1.6'
            if re.fullmatch(r"[A-Za-z0-9]{1,4}", nxt) and nxt.lower() not in _STOP: v.append(norm(t + nxt))       # 'DG8000 DT'
            out.append((t, [x for x in v if x]))
    # 'Brand Name 1500' style names whose only number is a bare digit group (HydroBoost 1500)
    for i, t in enumerate(toks):
        if t.lower() in brands and i + 1 < len(toks):
            j, parts = i + 1, []
            while j < len(toks) and len(parts) < 4 and toks[j].lower() not in _STOP and not (toks[j][0].islower() and not re.search(r"\d", toks[j])):
                parts.append(toks[j]); j += 1
            after = toks[j].lower() if j < len(toks) else ""
            if (len(parts) >= 2 and re.fullmatch(r"\d[\d\-/\.]*", parts[-1]) and re.search(r"[A-Za-z]", "".join(parts[:-1]))
                    and after not in _UNIT_WORDS and not any(p.lower() in _GENERIC for p in parts[:-1])):
                name = " ".join(parts); out.append((t + " " + name, ["N:" + norm("".join(parts)), norm("".join(parts))]))
    return out

class Guard:
    def __init__(self, path: Path):
        self.ok = False; self.known = set(); self.display = {}; self.brands = set(); self.names = []
        if path.exists():
            d = json.loads(path.read_text(encoding="utf-8"))
            self.known = set(d["known"]); self.display = d["display"]; self.brands = set(d.get("brands", []))
            self.ok = bool(self.known)
        self._sorted = sorted(self.known); self._disp_keys = list(self.display)

    def _is_known(self, v: str) -> bool:
        if v in self.known: return True
        if len(v) >= 5 and not v.startswith("N:"):                      # user typed the start of a known name (DG8000 for DG8000DT)
            i = bisect.bisect_left(self._sorted, v)
            return i < len(self._sorted) and self._sorted[i].startswith(v)
        if v.startswith("N:"):
            i = bisect.bisect_left(self._sorted, v); return i < len(self._sorted) and self._sorted[i].startswith(v)
        return False

    def check(self, question: str):
        if not self.ok: return None
        unknown, sugg = [], []
        for tok, variants in mentions(question, self.brands):
            if any(self._is_known(v) for v in variants): continue
            unknown.append(tok)
            for v in reversed(variants):
                for m in difflib.get_close_matches(v.replace("N:", ""), self._disp_keys, n=3, cutoff=0.8):
                    d = self.display.get(m, m)
                    if d not in sugg: sugg.append(d)
        return {"unknown": unknown, "suggestions": sugg[:3]} if unknown else None

    @staticmethod
    def output_message(hit: dict) -> str:
        """Shown INSTEAD of a model answer that mentioned a product the catalogue does not contain."""
        names = ", ".join(hit["unknown"][:2])
        return (f"I can't give you a reliable answer to that: my first answer mentioned '{names}', which I can't find in the product "
                "catalogue I was trained on, so I have withdrawn it. Please contact the sales team, or tell me what you need "
                "(what it is for, the water source and its depth or level, the flow and height you need, and your power supply) "
                "and I will look for products that are in the catalogue.")

    @staticmethod
    def message(hit: dict) -> str:
        names = ", ".join(hit["unknown"][:2])
        out = f"I can't find {names} in the product catalogue I was trained on, so I don't want to guess its details."
        if hit["suggestions"]: out += " Did you mean: " + ", ".join(hit["suggestions"]) + "?"
        return out + " Please check the model name, or contact the sales team to confirm. If you tell me what you need the equipment to do, I can suggest products that are in the catalogue."
