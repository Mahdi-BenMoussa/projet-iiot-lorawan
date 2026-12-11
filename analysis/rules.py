"""
Couche 4 — fonction 2 : moteur de règles.
- Seuils statiques (haut / bas) avec HYSTÉRÉSIS (évite le clignotement des alarmes)
- Fenêtre glissante : la règle porte sur la moyenne des N dernières valeurs
- Confirmation : il faut K dépassements consécutifs pour déclencher
- Seuil dynamique optionnel : baseline apprise (moyenne + k*écart-type)
"""
from collections import deque
from dataclasses import dataclass, field
import time
import numpy as np


@dataclass
class Rule:
    metric: str
    high: float            # seuil de déclenchement
    low: float             # seuil de retour à la normale (hystérésis, low < high)
    window: int = 3        # taille fenêtre glissante (moyenne des 3 dernières fenêtres)
    confirm: int = 2       # dépassements consécutifs requis
    severity: str = "WARNING"
    # état interne
    hist: deque = field(default_factory=deque, repr=False)
    count: int = 0
    active: bool = False

    def update(self, value):
        """Retourne un événement ('RAISE' / 'CLEAR') ou None."""
        self.hist.append(value)
        if len(self.hist) > self.window:
            self.hist.popleft()
        avg = float(np.mean(self.hist))
        if not self.active:
            self.count = self.count + 1 if avg > self.high else 0
            if self.count >= self.confirm:
                self.active, self.count = True, 0
                return ("RAISE", avg)
        elif avg < self.low:
            self.active = False
            return ("CLEAR", avg)
        return None


class DynamicBaseline:
    """Apprend la moyenne/écart-type sur les n_learn premières fenêtres (supposées saines)."""

    def __init__(self, n_learn=10, k=4.0):
        self.n_learn, self.k, self.vals = n_learn, k, []

    def ready(self):
        return len(self.vals) >= self.n_learn

    def learn(self, v):
        if not self.ready():
            self.vals.append(v)

    def thresholds(self):
        m, s = float(np.mean(self.vals)), float(np.std(self.vals)) or 1e-6
        return m + self.k * s, m + (self.k / 2) * s   # (high, low)


def default_rules():
    # Seuils calibrés sur CWRU 12k DE 0 HP (accélération en g) :
    #   sain (97)  : RMS~0.073  crête<=4.1  kurt~2.8  envBPFO<=0.009 envBPFI<=0.007
    #   IR  (105)  : RMS~0.29   crête~5.1   kurt~5.5  envBPFO~0.07   envBPFI~0.18
    #   OR  (130)  : RMS~0.67   crête~5.3   kurt~7.7  envBPFO~0.61   envBPFI~0.04
    return [
        Rule("kurtosis", high=4.0, low=3.5, severity="CRITICAL"),
        Rule("rms", high=0.20, low=0.15, severity="WARNING"),
        Rule("crest", high=4.8, low=4.4, severity="WARNING"),
        Rule("env_BPFO", high=0.20, low=0.12, severity="CRITICAL"),   # défaut bague extérieure
        Rule("env_BPFI", high=0.10, low=0.06, severity="CRITICAL"),   # défaut bague intérieure
        Rule("temp_c", high=70.0, low=65.0, severity="WARNING"),
    ]


class RuleEngine:
    def __init__(self, rules=None):
        self.rules = rules or default_rules()

    def evaluate(self, machine_id, feats):
        events = []
        for r in self.rules:
            if r.metric in feats:
                ev = r.update(feats[r.metric])
                if ev:
                    events.append({"ts": time.time(), "machine_id": machine_id,
                                   "metric": r.metric, "event": ev[0],
                                   "value": round(ev[1], 4), "severity": r.severity})
        return events

    def state(self):
        return {r.metric: r.active for r in self.rules}