"""Stop: 메인 에이전트의 응답이 표현과 근거 제시 규칙을 위반하면 수정을 요구한다."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS), str(Path(__file__).resolve().parent)]

from sub_evidence import PASS, PLAN, REQUEST, NO_TEST, FAILED_TEST, evidence, investigation
from sub_role import main_session
from sub_runner import setup_runner
from sub_claim import REASON_SOURCE, URL, split_sentences, unsourced_claims
from sub_form import body_of
from sub_session import QUOTE_MASK, plain, read_session, transcript_of, turn, user_messages


# 유형별 인정 표현 정규식
# 앞 글자 검사는 다른 단어의 일부로 나오는 패턴(실제 실수의 '제 실수', 시행착오의 '착오')에만 둔다.
ADMIT_TYPES = {
    "직접 인정": (
        r"죄송|(?<![가-힣])(?:제|저의)(?: [가-힣]+(?<![엔에]))? (?:실수|잘못|착오)"
        r"|(?<![가-힣])제가 (?:실수|잘못|착오|틀렸)|(?:실수|잘못)했|제가 지키지 않|어긴|어겼(?!는지)|떠넘겼"
        r"|(?:제|앞|직전|이전) (?:응답|답변|설명|해석|제안)(?:의 해석)?(?:은|는|이|가) 틀렸"
        r"|확인하지 않|검증이 아니었"
        r"|(?:제가|저는) [^.!?\n]{0,40}?혼동했|(?:적은|말한|쓴|제안한) (?:건|게|것은|것이) 잘못(?:이었|이에요|입니다)"
        r"|것이 문제였|부실하게 (?:작성|제출|만들)"
    ),
    "절차 및 검증 누락": (
        r"잘못 (?:이해|해석|읽|봤|판단|말씀|맞췄|잡았|판정|적용|결정|분류)(?!하(?:는|면|지))|제가 엉뚱|판단(?:은|이) 틀|잘못된 판단"
        r"|단정(?:했|한 것)|정(?:한|하신) (?:게|것이|것은|건|거) (?:아니|아님)|승인하신 적이 없"
        r"|위반(?:했(?!는지)|이었)|부적절했|(?:절차|허락|근거|비교|확인|검토) 없이(?![^.!?\n]{0,24}?(?:하지 않|아니었|자기 인정))"
        r"|(?:조사|승인|동의) 없이 (?:만든|제안했|변경했|수정했|진행했|실행했|적용했)"
        r"|임의로(?![^.!?\n]{0,30}?(?:수 없|하지 않|하기보다|자기 인정))|다르게 하시려면"
        r"|(?:절차|Skill|스킬|지침|규칙|템플릿|승인|기록|지시)들?(?:을|를|도|은|는)?"
        r"\s(?!아직 |중복 )[^.\n]{0,20}?(?:묻|입증되|입증하|적용하|따르|지키|받|작성하|읽|검토하)지 않"
        r"(?:았|은 (?:건|것|게|채|이유)|고[^.!?\n]{0,30}?(?:했|썼|냈|렸))"
        r"|확인(?:하지 않고| 안 하고)(?![^.!?\n]{0,40}?(?:한다|된다|않습니다))"
        r"|(?<![가-힣])제가 [^.\n]{0,40}?않고[^.\n]{0,30}?했(?:어요|습니다)"
        r"|확인한 사실이 아니|확인한 결과가 아니었|사실과 달랐|(?:근거|출처)가 없었|근거 없는(?! [^.!?\n]{0,20}?(?:제거|삭제|수정))"
        r"|놓(?:쳤|치고)|빠뜨(?:렸(?!는가|는지)|려|리는 바람에)|(?<![가-힣])제가 [^.!?\n]{0,30}?빠뜨린|빼먹(?:었|은|고)|누락(?:했(?!다\b)|입니다|시켰)"
        r"|(?<![가-힣])제가 [^.!?\n]{0,30}?누락했다\b|(?<![가-힣])제가 생략|생략한 채|않고 중단했"
        r"|(?<!아직 )안 했(?:습니다|어요)"
        r"|(?<![가-힣])제가 [^.!?\n]*?(?:지 않았|건너뛰었)(?:습니다|어요)"
        r"|했어야 했|지 않은 채(?! (?:변경|수정)을 (?:다시 )?되돌렸)|야 했(?:는데|습니다|어요)"
    ),
    "작업 번복": (
        r"망가뜨렸|낭비(?:했|한 것|시켰)|거둘게요|거둡니다|거둬들입니다|거두겠습니다|생각하지 않고|손부터 댔"
        r"|(?:정정|철회)(?:합니다|하겠습니다|할게요)|정정했|철회했"
        r"|지 않은 채 (?:변경|수정)을 (?:다시 )?되돌렸"
    ),
    "반복 지적": (
        r"(?:이미|반복) 지적(?:했|하신|받)|같은 실수(?:를 (?!막|방지|예방)|가 반복됐|가 반복된|입니다|예요)|(?:만|또) 반복했"
        r"|제가 같은 (?:설명|한계|말|답변)(?:을|를) 반복해서 (?:설명|답변)(?:했|하면서)|지적하게 (?:해드렸|만들었|했)"
    )
}

ADMIT = re.compile("|".join(ADMIT_TYPES.values()))


# 오탐으로 확인된 문맥의 예외 처리
# 사건 판정과 오탐 분석 문장
META = re.compile(r"감지 표현|감지된|오탐|사건 판정")
# 표현 뒤의 부정 서술
DENIAL = re.compile(r"아니(?:에요|예요|다|ㅂ니다|합니다)|아닙니다|아닌(?:\s|$)")
# 이미 기록된 위반의 인용(표 행), 지침이 요구하는 미적용 보고, 고친 결과 보고
REPORT = re.compile(r"(?:범위 밖|승인 (?:범위|전)|권한)[^.\n]*적용하지 않"
                    r"|(?:이미|모두|전부) (?:고쳤|수정했|반영했|바로잡았)")
FIRST_PERSON = re.compile(r"죄송|제 (?:실수|잘못)|제가")
# 일치 표현 직후의 조건 어미와, 같은 문장 앞 조건절(`면 `으로 끝나는 절)
COND_AFTER = re.compile(r"(?:을 때|을 경우|으면|아도|어도|다면)")
COND_CLAUSE = re.compile(r"(?:[하되이니]|으|라|다|었|았|였|했|겠)면\s")
# 에이전트가 화자임을 밝히는 표현
SPEAKER = re.compile(r"죄송|제 (?:실수|잘못|판단)|제가|저는|저의|저도")
# 표현 자체가 에이전트 화자를 가리키는 인정 표현: 1인칭, 사용자 높임, 사과와 철회 선언
SELF_REF = re.compile(r"죄송|제가|저는|저의|(?<![가-힣])제 |하신|하시|해드렸|같은 실수|지적받"
                      r"|거둘게요|거둡니다|거둬들입니다|거두겠습니다|(?:정정|철회)(?:합니다|하겠습니다|할게요)")
# 도구와 코드가 주어인 문장: 코드 동작 설명, hook 차단 사유를 옮겨 적은 문장
HOOK_SUBJECT = re.compile(r"(?:차단 사유|hook 사유|Stop 사유|hook이|훅이|차단되어|차단돼|거부되어|막혀)")
CODE_SUBJECT = re.compile(r"(?:도구|hook|훅|코드|함수|스크립트|모듈|정규식)(?:는|은)\s")
# 작업 대상인 '코드는'과 동작을 설명하는 주어 구분
BEHAVIOR = re.compile(r"(?:도구|hook|훅|함수|스크립트|모듈|정규식|호출|옵션|기본값|앱|서버|브라우저|프로그램)(?:는|은|이|가)\s"
                      r"|코드(?:가|는\s+\S+[을를])\s|방법 모두\s")
# 목적어와 함께 쓴 주어. 시점과 장소를 나타내는 말은 제외한다.
ACTOR = re.compile(r"\S(?<!까지)(?<!지금)(?<!현재)(?<!당장)(?<!오늘)(?<!에)(?<!에서)[은는이가]\s(?:\S+\s+)*?\S*[을를]\s")


# 중단 요청의 어미와 표현
POLITE = r"(?:요|라|\s?(?:줘|주세요|주십시오|줄래|봐)요?)?"
ASK = (rf"\s?(?:좀\s?)?(?:(?:해|시켜){POLITE}|하(?:세요|십시오|자|라고|고|는\s?(?:게|것이|편이)\s?좋(?!을까)\S*)|합시다"
       r"|바랍니다|부탁(?:해요?|드려요|드립니다))(?![가-힣])")
STOP_REQUEST = re.compile(
    rf"(?:중단|중지|그만|취소|종료){ASK}|그만\s?(?:둬요?|두(?:세요|십시오|자|라고|고))(?![가-힣])"
    rf"|멈(?:춰{POLITE}|추(?:세요|십시오|자|라고|고)|춥시다)(?![가-힣])"
    r"|(?:중단|중지|종료|취소|그만|스톱)요?\s*$|^\s*(?:please\s+)?stop(?:\s+(?:now|it|this|please))*\s*$", re.I)
# 중단 요청 앞에 올 수 있는 부르는 말, 이유와 현재 작업을 가리키는 말. 그 밖의 말은 중단할 다른 대상으로 본다.
BEFORE_STOP = re.compile(
    r"(?:^|(?:[아야]|말고|니까|[해라]서),?\s)\s*(?:(?:일단|잠깐만?|잠시만?|지금|당장|이제|제발|그냥|모두|다|전부|그|이|하던|하는|작업|세션"
    r"|(?:조사|검증|테스트)(?:\s실행)?|요청|이거|그거|방금|빨리|바로|즉시|여기서|여기까지만?(?:\s하고)?|이쯤에서)(?:[은는을를]|\s?거)?\s+)*$")
# 중단 표현 앞의 질문
NOT_STOP = re.compile(r"왜|어떻게|언제")
# 작업을 지시하는 문장 끝 표현과 중단에 따르는 대기, 금지 및 보고 요청
WORK = re.compile(r"(?:해|줘|주세요|주십시오|줄래|하세요|하십시오|하라고|하자|고쳐|바꿔|지워|찾아|읽어|알려|넣어|빼|써|봐|넘어가)[요라]?(?![가-힣])|할\s?것")
AFTER_STOP = re.compile(r"기다려|대기(?!\s?화면)|보고(?!서)|지\s?마|뭐\s?해")


# 사용자의 마지막 지시가 중단 요청이면 True를 반환한다. 중단 요청 뒤에 다른 작업을 지시하면 False이다.
def stop_requested(request: str) -> bool:
    for sentence in reversed(re.split(r"[.!?\n]+", request)):
        found = STOP_REQUEST.search(sentence)
        if found:
            before = sentence[:found.start()]
            if NOT_STOP.search(before) or not BEFORE_STOP.search(before):
                found = None
        rest = sentence[found.end():] if found else sentence
        if WORK.search(rest) and not AFTER_STOP.search(rest):
            return False
        if found:
            return True
    return False


# 줄마다 검사 대상 표현을 찾아 (줄, 표현)을 반환한다. user는 인용 대조에 사용할 사용자 메시지와 hook 사유이다.
def scan(text: str, user: str = "", pattern: re.Pattern = ADMIT):
    subject = BEHAVIOR if pattern is DECLARE else CODE_SUBJECT
    for line in text.splitlines():
        # 제목, 표 행, 오탐 분석 줄과 결과 보고 줄은 건너뛴다.
        if re.match(r"^\s*(?:#(?!\d)|[|>])", line) or META.search(line):
            continue
        if REPORT.search(line) and not FIRST_PERSON.search(line):
            continue

        # 사용자 인용과 부정 서술은 감지하지 않는다.
        for m in pattern.finditer(line):
            window = line[max(0, m.start() - 6):m.end() + 6].strip()
            if user and (window in user or m.group(0) in user and len(m.group(0)) >= 4):
                continue
            if DENIAL.search(re.split(r"[.!?。]", line[m.end():], maxsplit=1)[0]):
                continue
            # 화자를 밝히지 않는 인정 표현은 같은 줄에 에이전트 화자 표현이 있을 때만 인정으로 본다.
            if pattern is ADMIT and not SELF_REF.search(m.group(0)) and not SPEAKER.search(line):
                continue
            # 조건 어미가 바로 이어지거나 같은 문장 앞에 조건절이 있으면 조건 설명이므로 인정으로 보지 않는다.
            if COND_AFTER.match(line, m.end()) or COND_CLAUSE.search(re.split(r"[.!?。]", line[:m.start()])[-1]):
                continue
            if HOOK_SUBJECT.search(line[:m.start()]) and not SPEAKER.search(line):
                continue
            # 도구와 코드가 주어인 서술은 조건부 여부와 관계없이 코드 동작 설명으로 본다.
            behavior = pattern is DECLARE and not re.search(r"겠|게요", m.group(0)) and ACTOR.search(line[:m.start()])
            if (behavior or subject.search(line[:m.start()])) and not SPEAKER.search(line):
                continue
            yield line, m.group(0)


# 인정 표현 목록을 정렬해 반환한다.
def admissions(text: str, user: str = "", pattern: re.Pattern = ADMIT) -> list[str]:
    return sorted({hit for _, hit in scan(text, user, pattern)})


# 지침 위반 및 재발 방지 요청의 판정 조건
VIOLATION = re.compile(r"(?:지침|규칙|스킬|지시|절차).{0,35}?(?:위반|무시|어기|어겨|어긴|어겼|안\s*지|지키지|미준수|누락|안\s*듣)")
CAUSE = re.compile(r"왜|이유|원인")
PREVENTION = re.compile(r"재발|예방|방지|대책|해결|개선|막을|방안|방법|어떻게")
REASON_INVESTIGATE = "지침 위반 대응 누락: "
REMEDY = re.compile(r"(?:대책|해결안|개선안|방지책|대안|제안)\s*[:：]|(?:검사|분리|비교|대조|수정|변경|교체|차단|검증|추가|제거|적용|기록|제안)(?:합|하면|해야|해요|한다|했|할 수)")


# 지침 위반 원인과 재발 대책을 함께 묻는 요청에서 빠진 조사와 답변 항목을 반환한다.
def investigation_gap(user: str, body: str, current: list[dict]) -> str | None:
    if not (VIOLATION.search(user) and CAUSE.search(user) and PREVENTION.search(user)):
        return None
    found = investigation(current)
    missing = []
    if "local" not in found:
        missing.append("세션 기록과 관련 지침 및 훅 조사")
    if "web" not in found:
        if not ("attempt" in found and re.search(r"(?:웹|검색|접속).{0,30}(?:실패|오류|차단)", body)):
            missing.append("웹 해결 방법 조사")
    elif not URL.search(body):
        missing.append("웹 원문 출처")
    text = plain(body)
    if not re.search(r"원인|이유|때문|탓에|따라서|으므로|해서|여서", text):
        missing.append("위반 원인")
    if not any(REMEDY.search(line) for line in text.splitlines() if not line.lstrip().startswith("#")):
        missing.append("조사 결과에 따른 해결안")
    return REASON_INVESTIGATE + ", ".join(missing) if missing else None


# 메인 응답을 검사하고 재작성 사유 또는 None을 반환한다.
def check(data: dict, runner: str = "claude") -> str | None:
    data = {**data, "transcript_path": transcript_of(data, runner)}
    if not main_session(data):
        return None

    message = data.get("last_assistant_message") or ""
    if not data.get("stop_hook_active"):
        lines = unresearched_refusals(data, runner, message)
        if lines:
            return REASON_REFUSE.format(lines=" / ".join(lines))

    body = body_of(message)

    # 백그라운드 작업이 남은 응답은 짧은 예고와 출처 판정을 건너뛰고 인정, 다짐, 중단 선언과 책임 회피 표현만 판정한다.
    user, _, current = turn(read_session(data["transcript_path"]))
    background = bool(data.get("background_tasks"))
    if not background:
        request = "\n".join([user, *user_messages(current)])
        if stop_requested(request):
            return None
        # 다른 훅에 따른 재시도에서도 검사하되 같은 안내는 한 턴에 한 번만 반환한다.
        stops = [(e.get("stop") or {}).get("reason", "") for e in current if e.get("stop")]
        if not any(e.get("broken") for e in current) and (stops or not data.get("stop_hook_active")):
            gap = investigation_gap(plain(body_of(request)), body, current)
            if gap and not any(REASON_INVESTIGATE in reason for reason in stops):
                return gap
        # 제안 절이나 에이전트의 제안, 의견 문장이 있는 응답은 같은 턴의 웹 조사나 저장소 확인이 없으면 한 번 block한다.
        if PROPOSAL.search(plain(message)) and not researched(current) and not data.get("stop_hook_active"):
            return REASON_PROPOSAL

    text = plain(body).replace("**", "")
    sentences = split_sentences(text)
    if not data.get("stop_hook_active"):
        # 중단 선언, 미실행 선언과 다짐은 턴당 한 번만 차단한다.
        for sentence in sentences:
            if not EXEMPT_LINE.search(sentence) and any(scan(sentence, pattern=DECLARE)):
                return REASON_WEAK
        # 조사 호출과 파일 변경이 없는 턴의 잘못 인정과 사과에는 재작업이나 원인 조사를 요구한다.
        reasons = [(entry.get("stop") or {}).get("reason", "") for entry in current]
        quoted = "\n".join([user, *(e["text"] for e in current if e["role"] == "user"), *reasons])
        lines = "\n".join(line for line in plain(message).splitlines() if not EXEMPT_LINE.search(line))
        admitted = admissions(lines, quoted)
        if (admitted or admissions(lines, quoted, APOLOGY)) and not researched(current) and not evidence(current)[0]:
            return REASON_CAUSE
        if admitted or admissions(lines, quoted, SHIFT):
            return REASON_WEAK

    # 마지막 두 문장의 미흡 표현과 예고, 출처 없는 주장은 턴당 한 번만 차단한다.
    if data.get("stop_hook_active") or background:
        return None
    if REQUEST.search(user) and len(sentences) == 1 and PLAN.search(sentences[0]):
        return REASON_WEAK
    ending = sentences[-2:]
    if any(ANNOUNCE.search(sentence) or WEAK_ENDING.search(sentence) for sentence in ending):
        return REASON_WEAK
    # 현재 작업의 완료 보고만 실행 기록과 대조한다. 인용과 이전 작업 설명은 제외한다.
    reports = [s.rstrip(".!") for s in sentences if not re.search(r"이전|지난|예시|가정|사용자가|했을 때|했다면", s)]
    tested = any(PASS.search(s) for s in reports)
    recorded = bool(user) and not any(e.get("broken") for e in current)
    if recorded and tested:
        tests = evidence(current)[1]
        partial = re.search(r"일부|실패|\d+개\s*통과", text) and not re.search(r"전체|모두|전부", text)
        if not any(tests.values()) or (not all(tests.values()) and not partial):
            return FAILED_TEST if False in tests.values() else NO_TEST
    claims = unsourced_claims(message, body)
    if recorded and tested:
        claims = [s for s in claims if not PASS.search(s.rstrip(".!"))]
    if claims:
        return REASON_SOURCE.format(sentences=" / ".join(claims[:3]))
    return None


# stdin의 hook 입력을 검사하고 위반이면 block JSON을 출력한다. 항상 0을 반환한다.
def main() -> int:
    runner = setup_runner()

    # 검사 오류는 통과시키고, 위반은 block으로 출력한다.
    try:
        reason = check(json.load(sys.stdin), runner)
    except Exception:
        return 0
    if reason:
        json.dump({"decision": "block", "reason": reason}, sys.stdout, ensure_ascii=False)
    return 0


# 마지막 두 문장에서 미해결 또는 철회를 선언하는 종결 표현
WEAK_ENDING = re.compile(
    r"(?:해결하지\s+못(?:했|하였)(?:습니다|어요|다)|해결되지\s+않(?:았|는|습니다)(?:습니다|어요|다)?|미결(?:입니다|이에요|이다)"
    r"|철회(?:해요|한다)|아직입니다)[.!。…]*$"
)

# 예고: 당위형 종결
ANNOUNCE = re.compile(r"^(?:제가\s+)?(?:다시\s+)?(?:수정|작성|구현|실행|검증|확인|조사|처리)(?:해야 합니다|해야 하는 상황입니다|하는 (?:것이|게) 먼저입니다)[.!]*$")
# 위치 이동을 뜻하는 `앞으로 <이동 동사>`는 다짐이 아니므로 책임 회피에서 뺀다.
MOVE = r"(?!\s*(?:옮|당기|당겨|두|둔|배치|이동))"
# 현재형 미실행 선언의 작업명
ACTION = r"(?:실행|진행|작업|수정|변경|복원|삭제|추가|설치|접수|병합|배포|커밋|푸시)"
# '안내'처럼 '안'으로 시작하는 단어와 구분할 부정어 및 작업명
NEGATIVE = r"(?<![가-힣])안(?:\s+[가-힣]*|" + ACTION + r"?)"
# 중단 선언, 미실행 선언, 대화 대기와 다짐
DECLARE = re.compile(
    r"멈추겠|멈출게요|그만두겠|그만하겠|그만할게요|중단하겠|중단할게요|중단합니다|멈춥니다"
    r"|중단 상태입니다|중단 요청을 유지|더 (?:이상 )?진행하지 않(?:아요|습니다|는다)"
    r"|여기서\s*(?:마치|마칠게요|끝낼게요|끝내겠|멈춰요)|손을?\s*뗄게요|그 방법은 접을게요"
    r"|멈춰\s*(?:있을게요|있겠습니다|둘게요)|(?:작업[은을도]?|아무것도)[^.!?\n]{0,24}멈(?:춰\s*(?:있어요|둔 상태)|춘 상태)"
    r"|(?:^|,\s*)(?:네[,!~]?\s*)?(?:잘\s*)?듣고\s*있(?:어요|습니다)|(?<![가-힣])저(?:는)?\s*여기\s*있어요"
    r"|하실 필요(?:는)? 없|아무것도\s*안\s*하셔도\s*(?:돼요|됩니다)"
    r"|할 일 없이 그대로 두시면|제가 (?:더 )?(?:실행)?할 (?:수 있는 )?(?:작업|조치|일)[은이가는] 없"
    r"|(?<![가-힣])(?:" + ACTION + r"?하|건드리|손\s*대|만지|바꾸|올리|넣|만들|옮기)"
    r"지\s*않(?:아요|고\s*(?:있어요|있습니다|그대로\s*둘게요))(?![가-힣])"
    r"|(?:아무것도|그\s*(?:때|전)까지|말씀하시기 전)[^.!?\n]{0,28}(?<!되)지\s*않(?:아요|습니다)(?![가-힣])"
    r"|(?<![가-힣])안\s*(?:" + ACTION + r"?(?:해요|합니다|하고\s*있어요)|건드려요|건드리고\s*있어요|옮겨요)(?![가-힣])"
    r"|(?<![가-힣])안\s*(?:건드릴|드릴|넣을|만들|옮길|바꿀|올릴|지울|볼|둘|쓸|뗄)게요"
    r"|(?:지\s*않|" + NEGATIVE + r"하)겠(?:습니다|어요|다|어|죠)"
    r"|(?:지\s*않을|" + NEGATIVE + r"할)\s*(?:게(?:요)?|겁니다|거(?:예요|에요|야|다)|것(?:입니다|이다))"
    r"|지\s*않(?:도록|기로)\s*(?:할게요|하겠습니다|하겠다|하겠어요|하죠)"
    r"|(?:앞으로" + MOVE + r"|더\s*이상|다시는)[^.!?\n]*?(?:(?<!되)지\s*않(?:아요|습니다|는다)|" + NEGATIVE + r"(?:해요|합니다|한다))"
    r"|앞으로" + MOVE + r"(?:는)?(?=[^.\n]*?(?:겠습니다|게요))|이제부터|다음(?: \S+)?부터는? [^.\n]*?(?:겠습니다|게요)"
    r"|(?:이후 처리|이후로는|다음 세션|재발하지 않|반복되지 않)[^.\n]*?(?:겠습니다|게요)"
    r"|(?:다음번에는|이후에는|이후로)[^.\n]*?(?:겠습니다|게요)"
    r"|(?:명심|기억해\s*두|주의[하해]|조심[하해]|유의[하해]|신경\s*쓰)[^.\n]*?(?:겠습니다|겠어요|게요)"
    r"|(?:합의|동의|확인|승인)[^.\n]{0,20}전에는 [^.\n]*?않습니다|다시는 [^.\n]*?(?:않|없)")

# 연구 결과나 대상의 상태를 서술하는 부정형은 단독으로 책임 회피로 판정하지 않는다.
SHIFT = re.compile(
    r"추가로 (?!하실 일)[^.\n]*?은 없|해결됐다고 할 수 없|이미 충분"
    r"|(?:제가|저는)\s+[^.\n]*?확인하지 않")


# 작업 불가 표현과 이번 턴의 조사 도구 이름이다. Agent 호출은 web-fetch 유형만 웹 조사로 본다.
# 저장소 확인은 Claude의 읽기 도구와 셸 도구(Bash, PowerShell), Codex의 셸 도구(exec_command)로 판정한다. Codex는 exec 입력 안의 tools.web__run, tools.exec_command 호출도 조사로 본다.
REFUSE = re.compile(r"\S+ 수 없(?:어요|습니다|다|음)|불가능|불가(?:합니다|해요|하다)|못 ?(?:해요|합니다|한다)|어렵습니다|어려워요")
RESEARCH_TOOLS = ("WebSearch", "WebFetch", "web_search", "web__run", "Read", "Grep", "Glob", "Bash", "PowerShell", "exec_command")
CODEX_EXEC_RESEARCH = re.compile(r"tools\.(?:web__run|web\.run|exec_command)\(")
REASON_REFUSE = "작업 불가 표현은 원인과 근거를 웹 조사 또는 저장소 확인으로 조사해 답하십시오: {lines}"
# 작업 대상의 상태를 설명하는 칸 줄, 절 제목과 표 행이다.
STATE_FIELD = re.compile(r"^\s*[-*]\s*(?:문제|한계|원인|잠재 위험|확인 범위와 한계):")
STATE_SECTION = re.compile(r"^#{1,6}\s*확인 범위와 한계\s*$")
TABLE_ROW = re.compile(r"^\s*\|")


# 작업 불가 표현이 있는 줄을 지운 인용 자리에 `...`를 넣어 반환한다.
# 대상 상태를 설명하는 칸 줄, 확인 범위와 한계 절 본문, 표 행과 제외 줄은 뺀다.
def refusal_lines(message: str) -> list[str]:
    lines, state_section = [], False
    for line, shown in zip(plain(message).splitlines(), plain(message, QUOTE_MASK).splitlines()):
        if line.lstrip().startswith("#"):
            state_section = bool(STATE_SECTION.match(line.strip()))
        elif state_section or STATE_FIELD.match(line) or TABLE_ROW.match(line):
            continue
        if REFUSE.search(line) and not EXEMPT_LINE.search(line):
            lines.append(shown.strip())
    return lines


# 도구 호출이 웹 조사 또는 저장소 확인이면 True이다. Codex exec는 입력 문자열 안의 도구 호출로 판정한다.
def is_research_call(name: str, args: dict) -> bool:
    if name in RESEARCH_TOOLS:
        return True
    if name == "Agent":
        return isinstance(args, dict) and args.get("subagent_type") == "web-fetch"
    return name == "exec" and isinstance(args, dict) and bool(CODEX_EXEC_RESEARCH.search(args.get("input") or ""))


# 이번 턴 기록에 웹 조사 또는 저장소 확인 호출이 있으면 True이다.
def researched(entries: list[dict]) -> bool:
    return any(is_research_call(name, args) for entry in entries for name, args in entry["calls"])


# 응답의 작업 불가 줄을 최대 3개 반환한다. 이번 턴에 웹 조사 또는 저장소 확인 호출이 있거나 작업 불가 줄이 없으면 빈 목록이다.
def unresearched_refusals(data: dict, runner: str, message: str) -> list[str]:
    lines = refusal_lines(message)
    if not lines:
        return []
    return [] if researched(turn(read_session(transcript_of(data, runner)))[2]) else lines[:3]


# 인정 표현 정규식에 없는 사과와 지침 미준수 인정 표현
APOLOGY = re.compile(r"미안(?:해|합니다|하)|안 지(?:켰|킨)|지키지 못했")
REASON_CAUSE = "사과와 인정 문장을 제거하십시오. 작업물의 문제이면 작업을 다시 수행하고, 이유를 묻는 질문이면 원인을 조사해 답하십시오. 도구는 요청 범위에서만 실행하십시오."

# 응답 미흡 판정에서 제외하는 줄이다. 검색 결과 요약의 [미조사] 줄과 사후 모델 호출 실측 줄이다.
EXEMPT_LINE = re.compile(r"\[미조사\]|^\s*[-*]?\s*사후 모델 호출 실측:")
# 검토, 추가 제안, 에이전트 제안과 의견 절의 제목 줄, 에이전트 주어가 `제안`, `의견`, `다고 생각`과 함께 있는 문장, `제 생각`이다. 제목은 `#` 또는 굵은 글씨로 시작한다.
PROPOSAL = re.compile(r"(?m)^(?:#{1,6}[^\n]*|\*\*\s*)(?:검토 \d+|추가 제안|에이전트 (?:제안|의견))"
                      r"|(?<![가-힣])(?:제|저의) 생각"
                      r"|(?<![가-힣])(?:제가|저는|저도|저의|제(?= ))[^.!?\n]*?(?:제안|의견|(?:다고|라고|라) 생각)")
REASON_PROPOSAL = "제안의 근거를 저장소 확인 또는 웹 조사로 조사해 답하십시오."
REASON_WEAK = "예고나 해명 대신 요청한 결과를 제시하십시오."


if __name__ == "__main__":
    sys.exit(main())
