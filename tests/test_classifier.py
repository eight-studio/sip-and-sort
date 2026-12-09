import pytest

from sip_and_sort.classifier import (
    Category,
    Scenario,
    categorize,
    check_candidate,
    detect_bulk_mail,
    detect_scenario,
    find_keywords,
    strip_quoted,
)
from conftest import load_email


# ---------------------------------------------------------------- 키워드 매칭


def test_korean_keyword_ignores_spacing():
    assert find_keywords("유료광고 문의드립니다", ["유료 광고"]) == ["유료 광고"]


def test_short_uppercase_english_keyword_is_case_sensitive():
    assert find_keywords("PR 패키지를 보내드려요", ["PR"]) == ["PR"]
    assert find_keywords("we will improve the product", ["PR"]) == []


def test_english_keyword_uses_word_boundary():
    assert find_keywords("Thanks for the campaign!", ["campaign"]) == ["campaign"]
    assert find_keywords("campaigner newsletter", ["campaign"]) == []
    assert find_keywords("Let's talk about a Brand  Deal", ["brand deal"]) == ["brand deal"]


def test_ppl_matches_next_to_korean():
    assert find_keywords("PPL문의", ["PPL"]) == ["PPL"]


def test_strip_quoted_removes_previous_conversation():
    text = "새 내용\n\n2026년 10월 1일 (목) 오전 10:00, 누군가님이 작성:\n> 단가 안내"
    assert "단가" not in strip_quoted(text)


# ---------------------------------------------------------------- 후보 판별 / 대량메일


@pytest.mark.parametrize(
    "name", ["price_inquiry", "unpaid_collab", "gift_offer", "ambiguous", "english_price"]
)
def test_collab_mails_are_candidates(name, config, my_addresses):
    result = check_candidate(load_email(name), config, my_addresses)
    assert result.is_candidate, result
    assert result.matched_keywords


def test_non_collab_mail_is_not_candidate(config, my_addresses):
    # "피드백" 같은 일상 단어는 협업 키워드로 오인하지 않는다
    result = check_candidate(load_email("non_collab"), config, my_addresses)
    assert not result.is_candidate
    assert result.excluded_reason is None


@pytest.mark.parametrize(
    "name, reason_part",
    [
        ("newsletter", "List-Unsubscribe"),
        ("ad_subject", "(광고)"),
        ("bcc_bulk", "발신자=수신자"),
    ],
)
def test_bulk_mails_are_excluded(name, reason_part, config, my_addresses):
    result = check_candidate(load_email(name), config, my_addresses)
    assert not result.is_candidate
    assert reason_part in result.excluded_reason


def test_bcc_only_mail_is_excluded_when_my_address_missing():
    email = load_email("price_inquiry")
    email.to = ["someone-else@example.net"]
    assert "BCC" in detect_bulk_mail(email, {"creator@example.com"})


def test_alias_address_is_treated_as_mine():
    email = load_email("price_inquiry")
    email.to = ["business@my-domain.example"]
    assert detect_bulk_mail(email, {"creator@example.com", "business@my-domain.example"}) is None


def test_noreply_sender_is_bulk():
    email = load_email("price_inquiry")
    email.sender_email = "no-reply@brand-example.co.kr"
    assert "자동발송" in detect_bulk_mail(email)


def test_bulk_heuristics_can_be_disabled(config, my_addresses):
    config["keywords"]["exclude_bulk_mail_heuristics"] = False
    assert check_candidate(load_email("newsletter"), config, my_addresses).is_candidate


# ---------------------------------------------------------------- 분류


@pytest.mark.parametrize(
    "name, expected",
    [
        ("price_inquiry", Category.PAID_AD),
        ("english_price", Category.PAID_AD),
        ("unpaid_collab", Category.BRAND_SPONSORSHIP),  # "원고료" 가 있어도 무가 신호가 우선
        ("gift_offer", Category.BRAND_SPONSORSHIP),
        ("ambiguous", Category.OTHER),
    ],
)
def test_categorize(name, expected):
    assert categorize(load_email(name)) is expected


# ---------------------------------------------------------------- A/B/C 판별


@pytest.mark.parametrize(
    "name, expected",
    [
        ("price_inquiry", Scenario.PRICE_QUOTE),
        ("english_price", Scenario.PRICE_QUOTE),
        ("unpaid_collab", Scenario.DECLINE_UNPAID),
        ("gift_offer", Scenario.GIFT_ACCEPT),
    ],
)
def test_detect_scenario(name, expected):
    result = detect_scenario(load_email(name))
    assert result.scenario is expected, result.reasons
    assert result.reasons


@pytest.mark.parametrize("name", ["ambiguous", "mixed_ab", "reply_with_quote"])
def test_ambiguous_mails_need_manual_review(name):
    assert detect_scenario(load_email(name)).scenario is None


def test_gift_without_explicit_no_obligation_is_not_c():
    email = load_email("gift_offer")
    email.body = "저희 신제품을 선물로 보내드리고 싶습니다."
    assert detect_scenario(email).scenario is None


def test_no_obligation_cancels_unpaid_decline():
    email = load_email("unpaid_collab")
    email.body = "무상으로 제품을 보내드리고 싶어요. 업로드 의무 없습니다."
    assert detect_scenario(email).scenario is Scenario.GIFT_ACCEPT


def test_partial_no_obligation_does_not_cancel_unpaid_decline():
    # 본 제품은 릴스 · 업로드를 요구하고, '추가 선물'만 노출 의무가 없는 무가 협업 메일
    email = load_email("unpaid_collab")
    email.body = (
        "립 세럼 2종과 함께 톤온 5종을 추가 선물로 제공해 드립니다!\n"
        "콘텐츠는 메인 제품인 립 세럼을 중심으로 제작해 주시면 되며,\n"
        "추가로 제공되는 톤온 5종은 콘텐츠 내 노출 의무 없이 자유롭게 사용해 주시면 됩니다.\n"
        "조건: 제품 제공형 무가 협업\n"
        "콘텐츠: 인스타그램 릴스 1회 제작\n"
        "업로드: 수령 후 7일 이내"
    )
    result = detect_scenario(email)
    assert result.scenario is Scenario.DECLINE_UNPAID, result.reasons


def test_gift_is_lowest_priority_against_unpaid_decline():
    # 선물(C) 신호와 무가 협업(B) 신호가 함께 있으면 B 로 판단 (선물은 가장 낮은 우선순위)
    email = load_email("unpaid_collab")
    email.body = (
        "신제품을 선물로 보내드리고 싶어요. 다른 제품은 리뷰 의무 없이 써 보셔도 됩니다.\n"
        "무가 협업으로 인스타그램 피드 업로드 1회 부탁드립니다."
    )
    assert detect_scenario(email).scenario is Scenario.DECLINE_UNPAID


def test_obligation_words_inside_no_obligation_sentence_are_ignored():
    from sip_and_sort.classifier import get_rules, obligation_outside_negation

    rules = get_rules()
    assert obligation_outside_negation("업로드나 리뷰 의무는 전혀 없으니 편하게 써 주세요.", rules) == []
    assert obligation_outside_negation("노출 의무 없이 쓰셔도 됩니다.\n릴스 1회 업로드 부탁드려요.", rules) == [
        "업로드", "릴스",
    ]


def test_rules_can_be_overridden(config):
    from sip_and_sort.classifier import get_rules

    config["rules"] = {"price_inquiry": ["얼마"]}
    rules = get_rules(config)
    assert rules["price_inquiry"] == ["얼마"]
    assert detect_scenario(load_email("price_inquiry"), rules).scenario is None


# ---------------------------------------------------------------- D 공동구매 거절


def _mail(subject, body):
    from sip_and_sort.message import Email

    return Email(
        id="m", thread_id="t", subject=subject, body=body, sender="김담당 <pr@brand-example.co.kr>", sender_name="김담당",
        sender_email="pr@brand-example.co.kr", to=["me@example.com"], cc=[], headers={},
    )


def test_group_buy_is_scenario_d_regardless_of_spacing():
    for text in ("공동구매 진행 제안드립니다", "공동 구매 진행을 제안드립니다"):
        result = detect_scenario(_mail("제안드립니다", text))
        assert result.scenario is Scenario.DECLINE_GROUP_BUY
        assert Scenario.DECLINE_GROUP_BUY.template_key == "decline_group_buy"


def test_group_buy_takes_priority_over_other_scenarios():
    email = _mail("공동구매 문의", "공동구매 진행 시 단가가 어떻게 되시는지 궁금합니다. 제품만 제공, 업로드 필수")
    assert detect_scenario(email).scenario is Scenario.DECLINE_GROUP_BUY


def test_group_buy_counts_as_candidate_without_collab_keywords():
    from sip_and_sort.config import DEFAULT_CONFIG

    result = check_candidate(_mail("공동구매 제안", "저희 제품 공동구매를 함께하고 싶습니다."), DEFAULT_CONFIG)
    assert result.is_candidate and "공동 구매" in result.matched_keywords


def test_unpaid_keyword_does_not_match_inside_obligation_word():
    """'노출 의무가 없는' 의 '무가' 를 무가 협업 표현으로 잘못 보지 않는다."""
    assert find_keywords("노출 의무가 없는 선물입니다", ["무가", "무상"]) == []
    assert find_keywords("무가 협업 제안드립니다", ["무가"]) == ["무가"]
    assert find_keywords("제품을 무상으로 제공", ["무상"]) == ["무상"]


def test_gift_with_obligation_word_and_review_mention_stays_gift():
    """선물 + '의무가 없' + 다른 문장의 '리뷰' 언급이 '의무가' 때문에 B 무가 거절로 바뀌지 않는다."""
    email = _mail("선물 보내드려요", "작은 선물을 보내드리고 싶어요. 노출 의무가 없습니다.\n다른 분들 리뷰가 좋았던 제품이에요.")
    assert detect_scenario(email).scenario is Scenario.GIFT_ACCEPT


def test_collab_asking_fee_with_bonus_gift_is_price_quote():
    """릴스 협업 + '진행 비용' 문의 + [단순 선물] 추가 제품 메일은 C 가 아니라 A 단가 안내."""
    result = detect_scenario(load_email("collab_with_bonus_gift"))
    assert result.scenario is Scenario.PRICE_QUOTE, result.reasons


def test_bonus_gift_with_content_request_is_not_gift_accept():
    """비용 문의가 없어도, '의무 없음' 문장 밖에 릴스 · 업로드 요구가 있으면 순수 선물(C)로 보지 않는다."""
    email = load_email("collab_with_bonus_gift")
    email.body = email.body.replace("협업 가능여부와 진행 비용(2차 활용(6개월) 포함 조건)을 안내해주시면 감사하겠습니다.", "")
    assert detect_scenario(email).scenario is not Scenario.GIFT_ACCEPT


@pytest.mark.parametrize("text", [
    "진행 비용을 안내해 주세요", "진행비용 알려주시면 감사하겠습니다", "협업 비용이 궁금합니다",
    "비용을 알려주시면 내부 검토하겠습니다", "희망 금액을 회신 부탁드립니다",
])
def test_fee_request_phrases_are_price_inquiry(text):
    assert detect_scenario(_mail("협업 문의", text)).scenario is Scenario.PRICE_QUOTE


def test_fee_inquiry_with_bonus_gift_is_paid_ad():
    """진행 비용을 묻는 협업 메일은 '[단순 선물]' 추가 제품이 있어도 유료광고 라벨."""
    assert categorize(load_email("collab_with_bonus_gift")) is Category.PAID_AD


def test_unpaid_mail_with_price_word_stays_brand_sponsorship():
    assert categorize(_mail("협업", "무가 협업으로 진행하며 별도 단가는 없습니다. 릴스 업로드 부탁드립니다.")) is Category.BRAND_SPONSORSHIP
