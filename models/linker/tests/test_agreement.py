import pandas as pd
import pytest

from models.linker.agreement import cohen_kappa


def test_kappa():
    a = pd.Series(["cocoa", "none", "none", "sugar"])
    assert cohen_kappa(a, a) == 1.0
    # 3/4 agree; chance agreement = 0.25*0 + 0.5*0.75 + 0.25*0.25 = 0.4375 → (0.75-0.4375)/(1-0.4375)
    assert cohen_kappa(a, pd.Series(["cocoa", "none", "none", "none"])) == pytest.approx(0.5556, abs=1e-3)
