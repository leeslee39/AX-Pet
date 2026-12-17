"""식단 미션 사진 판정용 ViT — 파인튜닝 · 앱 인증 사진 수집 · 지식 증류.

    collect_from_app.py  앱 식단 인증 기록(DB)에서 학습용 CSV 생성
    finetune.py          교사 모델(SigLIP 계열 비전 인코더 + 분류 층) 파인튜닝
    distill.py           교사 → 학생(DeiT-Tiny) 지식 증류
    categories.py, dataset.py, encoder.py, metrics.py  공통 모듈
"""
