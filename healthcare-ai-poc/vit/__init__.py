"""식습관 미션 사진 판정용 ViT — 멀티모달 LLM에서 떼어 낸 비전 인코더 + 카테고리 분류 층.

    build_encoder.py  Gemma(또는 SigLIP)에서 비전 인코더만 떼어 저장
    train_head.py     카테고리 사진으로 분류 층 학습
    classifier.py     서버에서 쓰는 판정기 (judge_food 와 같은 형태로 결과를 돌려준다)
"""
