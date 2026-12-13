"""식습관 미션 카테고리 — app/prompts/coach.txt 의 category 키와 같아야 한다."""

CATEGORIES: list[str] = ["vegetables", "protein", "fruit", "wholegrain", "low_sugar", "home_cooked"]

LABELS_KO: dict[str, str] = {
    "vegetables": "채소", "protein": "단백질", "fruit": "과일",
    "wholegrain": "통곡물", "low_sugar": "저당", "home_cooked": "집밥",
}

# 학습 없이 SigLIP 텍스트 인코더로 판정할 때 쓰는 문장 (영어가 정확도가 높다)
ZERO_SHOT_PROMPTS: dict[str, list[str]] = {
    "vegetables": ["a photo of a salad", "a photo of a dish with lots of vegetables", "a photo of korean vegetable side dishes"],
    "protein": ["a photo of grilled chicken breast", "a photo of eggs, tofu or fish", "a photo of a high protein meal"],
    "fruit": ["a photo of fresh fruit", "a photo of sliced apples, bananas or berries"],
    "wholegrain": ["a photo of brown rice or multigrain rice", "a photo of whole wheat bread", "a photo of oatmeal"],
    "low_sugar": ["a photo of unsweetened plain food", "a photo of a sugar-free drink or plain yogurt"],
    "home_cooked": ["a photo of a home cooked korean meal", "a photo of rice, soup and side dishes at home"],
}
