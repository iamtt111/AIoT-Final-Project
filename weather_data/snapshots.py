"""保存來源快照前執行資料契約驗證。"""

from django.core.exceptions import ValidationError

from .models import EnvironmentalSnapshot


def save_official_snapshot(snapshot: EnvironmentalSnapshot) -> EnvironmentalSnapshot:
    if snapshot.synthetic:
        raise ValidationError({"synthetic": "官方來源快照必須明確標示為非合成資料"})
    snapshot.full_clean()
    snapshot.save()
    return snapshot
