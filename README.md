# 📋 제안요청서 법령·지침 최신화 체크 도구

국가법령정보센터(law.go.kr) Open API를 실시간으로 조회해, **제안요청서·과업지시서·계약서에 인용된
법령명과 조문이 지금도 유효한지** 자동으로 점검하는 Streamlit 앱입니다.

- 법령명이 현행 **정식 명칭**인지 (약칭, 제명 변경, 폐지·삭제 여부)
- **시행일자·공포일자·소관부처**와 공포됐지만 아직 시행 전인 **시행 예정 개정(D-day)**
- 인용한 **제N조 제N항 제N호**가 실제 조문 구조에 존재하는지, 삭제·변경 표시가 있는지
- **법률 → 시행령 → 시행규칙** 체계와 위임 조문, 직전 시행본과의 **조문 단위 신구 비교**
- 결과를 **인터랙티브 차트**(상태 도넛·인용 트리맵·시행예정 타임라인·법령 관계망)와
  **신구법 Diff 뷰어**로 보여 주고, **엑셀(다중 시트)·CSV·Markdown·HTML·JSON**으로 내려받기

> 이 도구는 참고용 자동 점검 도구입니다. 검색 실패나 명칭 불일치만으로 폐지 여부를 단정하지 않으며,
> 시행일·개정 연혁·조문의 실제 적용 여부는 반드시 국가법령정보센터 공식 원문에서 최종 확인하세요.

---

## 1. 화면 구성

| 탭 | 하는 일 |
|---|---|
| 🏠 **시작/요약** | 최근 검사 결과 요약, 샘플 법령 6건 즉시 검사, 각 탭으로 이동 |
| 📄 **문서 검사** | 한글·워드·PDF 등 **여러 파일**을 올리면 법령명·조문·별표 인용을 자동 추출하고 일괄 검사. 파일별 읽기 결과·추출 목록 편집, 결과 차트 요약 |
| 📈 **대시보드** | 최근 결과를 **KPI 카드·상태 도넛·언급 순위·법령→조문 트리맵·시행예정 타임라인·인용 관계망**으로 한 화면에. 상태 필터·빠른 검색·조치 항목 드릴다운 |
| 🔗 **인용 조문 검증** | 「법령명」 제N조 제N항 제N호를 실제 조문 구조와 대조(항·호 불일치, 삭제 조문 표시) |
| 🔎 **법령 조회** | 단건 조회(정식명칭·시행 예정·폐지·별표·위임법령·연혁·관련 조례), **본문 키워드로 법령 찾기**, 시행예정 D-day 타임라인 |
| ⚖️ **조문 조회** | 조문 본문·항·호·목 구조, 조문 시행일·변경 표시, 조문 개정 이력 |
| 🏛️ **법령 체계·신구 비교** | 법률→시행령→시행규칙 존재·시행일과 **관계망 그래프**, 위임조문 3단비교, 직전 시행본과 조문 비교, **신구 조문 Diff 뷰어**(추가 초록·삭제 빨강), 법제처 신구법 대조표 |
| 📊 **엑셀 일괄** | '법령명' 컬럼이 있는 엑셀/CSV를 올려 일괄 조회(구분 자동 추정) |
| ❓ **도움말** | 상태 색상 의미, 지원 형식, FAQ, API·오픈소스 출처, 변경 이력 |

### 검사 결과 색상

| 표시 | 의미 | 조치 |
|---|---|---|
| ✅ 명칭 일치 | 정식 명칭과 같음 | 없음 |
| 🔵 명칭 일치(구분 보정) | 법령/행정규칙/자치법규 구분을 잘못 넣어도 자동으로 찾음 | 구분 표기 정리 |
| 🟣 약칭 사용 | '정보통신망법' 같은 약칭 | 정식명칭 표기 권장 |
| 🟠 제명 변경 | 구 명칭(예: 국가정보화 기본법) | 현행 명칭으로 수정 |
| ❗ 명칭 불일치 | 정확히 같은 법령이 없고 유사 후보만 있음 | 후보 확인 후 표기 수정 |
| ⛔ 폐지 표시 | 폐지·삭제 데이터로 확인됨 | 대체 법령 확인 |
| ⚠️ 검색결과 없음/오류 | 결과 없음 또는 통신 오류 | 원문 확인 후 재시도 |

---

## 2. 빠른 시작

### 로컬 실행

```bash
git clone https://github.com/gmyang4u/law-check-tool.git
cd law-check-tool
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 인증값 설정(둘 중 하나)
export LAW_API_OC="발급받은_OC_값"
# 또는 .streamlit/secrets.toml 파일에 LAW_API_OC = "발급받은_OC_값"

streamlit run app.py
```

### Streamlit Community Cloud 배포

1. https://share.streamlit.io → **Create app** → 이 저장소 선택, Main file: `app.py`
2. 앱 **Settings → Secrets** 에 아래 입력 후 저장(자동 재시작)

   ```toml
   LAW_API_OC = "발급받은_OC_값"
   ```

3. 사이드바의 **🔌 API 연결 진단** 버튼으로 인증 상태를 확인합니다.

자세한 배포 절차는 [`DEPLOY_GUIDE.txt`](DEPLOY_GUIDE.txt)를 참고하세요.

### OC(인증값) 발급

1. https://open.law.go.kr → 회원가입/로그인 → **OPEN API 활용 신청**
2. 신청 시 **서버 IP 또는 도메인**을 등록해야 합니다. Streamlit Cloud에서 쓰려면 배포 후 안내되는
   아웃바운드 IP/도메인을 등록하거나, IP 제한이 없는 사용 형태를 확인하세요.
3. 발급된 OC 값을 Secrets(`LAW_API_OC`)에 넣습니다. **소스코드에 직접 쓰지 마세요.**

> 인증값이 없어도 **문서에서 법령명·조문을 추출하는 기능**은 동작합니다(조회만 불가).

---

## 3. 지원 문서 형식

| 형식 | 지원 내용 |
|---|---|
| **hwp** (5.x) | OLE2 + deflate 직접 파싱. 표·본문 수집, 배포용·보안 문서는 `PrvText` 미리보기 본문으로 대체 |
| **hwpx** | ZIP + OWPML(XML) 직접 파싱. 표·글상자 안 문단까지 수집 |
| **docx** | 본문·표·머리말/꼬리말·글상자(`txbxContent`) 문구 |
| **pdf** | 텍스트 PDF만(pypdf). 이미지 스캔 PDF는 OCR이 필요해 안내 후 중단 |
| **txt / md / html / csv / xml** | 인코딩 자동 판별(UTF-8·UTF-8 BOM·CP949·EUC-KR·UTF-16), HTML은 태그·스크립트 제거 |

여러 파일을 동시에 올리면 파일 경계 표지를 넣어 하나로 합친 뒤 검사합니다. 파일별 글자 수·인코딩·실패 사유를 표로 보여 줍니다.

---

## 4. 사용하는 법제처 Open API

| 기능 | endpoint · target | 앱에서 쓰는 곳 |
|---|---|---|
| 법령·행정규칙·자치법규 검색 | `lawSearch.do` · `law` / `admrul` / `ordin` | 명칭 검사, 구분 보정 |
| 시행일 법령 목록(시행 예정/연혁) | `lawSearch.do` · `eflaw` + `nw=2`(시행예정)·`nw=1`(연혁) | 시행 예정 개정, 신구 비교용 이전 시행본 |
| 본문 키워드 검색 | `lawSearch.do` · `law` + `search=2` | "이 문구가 든 법령 찾기" |
| 법령 본문 | `lawService.do` · `law` / `eflaw`(+`efYd`) | 조문·부칙·별표 구조 |
| 조문(조항호목) | `lawService.do` · `lawjosub`(+`JO`) | 제N조 제N항 제N호 검증, 조문 본문 |
| 3단비교(위임조문) | `lawService.do` · `thdCmp` + `knd=2` | 법률→시행령→시행규칙 위임 매핑 |
| 신구법 대조 | `lawService.do` · `oldAndNew` | 법제처 신구법 대조표 |
| 위임법령 | `lawService.do` · `lsDelegated` | 이 법령이 위임한 하위법령 목록 |
| 별표·서식 | `lawSearch.do` · `licbyl` | 별표·서식 목록 |
| 법률명 약칭 | `lawSearch.do` · `lsAbrv` | 약칭 사전 보조 |
| 삭제(폐지) 데이터 | `lawSearch.do` · `datDel` | 검색 실패 시 폐지 여부 보조 판단 |
| 조문 개정 이력 | `lawSearch.do` · `lsJoHstInf` | 조문 변동 이력 |
| 연계 자치법규 | `lawSearch.do` · `lnkLs` | 관련 조례 확인 |

### 통신 안정성

- 재시도: `404·408·429·5xx` 및 타임아웃에 선형 백오프로 최대 3회
- 최소 호출 간격 0.35초, 동시 조회 수(1~4) 조절 가능 → 429 발생 시 1로 낮추기
- 응답 가드: **빈 본문·HTML 안내 페이지·인증 실패 문구**를 구분해 원인별 안내
- 캐시: 메모리 1시간 + 디스크 24시간(임시 폴더). 사이드바에서 즉시 비우기 가능

---

## 5. 테스트와 검증

```bash
pip install -r requirements-dev.txt
pytest            # 207개 테스트 (네트워크 호출 없음)
ruff check .      # 정적 검사 (ruff.toml 기준)
```

- `tests/test_xmlparse.py` — lawSearch/lawService/thdCmp/oldAndNew/목록형 XML 파싱(표본 응답 사용)
- `tests/test_extract.py` — 법령명·조문(항·호·목)·별표 추출, 약칭/제명 변경, 구분 추정
- `tests/test_httpclient.py` — 재시도·레이트리밋·인증 실패·HTML/빈 응답·캐시
- `tests/test_api.py` — target별 파라미터(`nw`, `search=2`, `JO` 변환), `lawjosub` 실패 시 본문 폴백
- `tests/test_verify.py` — 명칭·조문 판정, 시행 예정 정렬, 신구 비교, 법령 체계
- `tests/test_report.py` — 엑셀 다중 시트·상태 색상·수식 인젝션 방지, Markdown/HTML/JSON(차트 요약 포함)
- `tests/test_charts.py` — 상태 분포·인용 순위·트리맵·타임라인·관계망 그림과 빈 데이터 방어
- `tests/test_ui.py` — KPI 카드·배지·빈 상태·막대 목록·단어 단위 Diff, HTML 이스케이프
- `tests/test_textio.py` — 인코딩·docx·hwpx·PDF(스캔)·CSV·HTML 추출
- `tests/test_app.py` — Streamlit `AppTest`로 앱 렌더링·붙여넣기 추출 흐름·대시보드 빈 상태 확인
- `tests/test_app_flow.py` — 가짜 API로 문서 검사 → 조문 검증 → 다운로드까지 전체 흐름 실행

---

## 6. 프로젝트 구조

```
app.py                       Streamlit 화면(탭·결과 표시·다운로드)
lawcheck/
  config.py                  상수·약칭/제명변경 사전·상태 정의
  hwpreader.py               HWP/HWPX 텍스트 추출(표준 라이브러리 구현)
  textio.py                  문서 형식별 텍스트 추출·인코딩 판별
  extract.py                 법령명·조문·별표 인용 추출, 정규화, 약칭 해석
  httpclient.py              재시도·레이트리밋·캐시·오류 분류
  xmlparse.py                법제처 XML 관용 파서
  api.py                     target별 API 래퍼
  verify.py                  명칭·조문·체계·신구 비교 판정 로직
  charts.py                  인터랙티브 시각화(도넛·막대·트리맵·타임라인·관계망, Plotly)
  ui.py                      커스텀 CSS·KPI 카드·상태 배지·빈 상태·신구 Diff HTML
  report.py                  DataFrame·엑셀·CSV·Markdown·HTML·JSON 출력
  utils.py                   날짜·문자열 소도구
law_utils.py, hwp_reader.py  v2 호환 계층(이전 이름 그대로 동작)
ruff.toml                    정적 검사(ruff) 기준
samples/                     체험용 가상 제안요청서 발췌문
tests/                       pytest 테스트(네트워크 불필요)
```

---

## 7. 한계와 유의사항

- **참고용 자동 점검**입니다. 최종 인용 정확성은 law.go.kr 원문으로 확인하세요.
- 검색 결과 없음/명칭 불일치는 **폐지를 뜻하지 않습니다**(삭제 데이터 목록까지 보조 확인).
- **행정규칙·자치법규**는 조문 단위 자동 조회를 지원하지 않습니다(원문 확인 안내).
- 조문 검증은 **현행 조문** 기준입니다. 과거 특정 기준일의 적용 법령(행위시법), 부칙 경과조치,
  조문 해석은 판정하지 않습니다.
- 이미지로만 된 스캔 PDF는 OCR이 필요합니다(한글·워드 원본 권장).
- 시행 예정 개정 조회는 법령마다 1회 추가 호출하며, 실패 시 "확인 안 함"으로 표시됩니다.
- API 호출 한도(429)에 걸리면 동시 조회 수를 낮추고 잠시 후 다시 시도하세요.

---

## 8. 참고한 오픈소스

| 저장소 | 참고한 부분 |
|---|---|
| [chrisryugj/korean-law-mcp](https://github.com/chrisryugj/korean-law-mcp) | 법제처 API 사용 패턴, `eflaw`의 `nw` 필터, 빈 응답·HTML 안내 페이지 방어, 조문 인용 검증(`verify_citations`) 설계, 조문 JSON의 항·호·목 구조 |
| [ChangooLee/mcp-kr-legislation](https://github.com/ChangooLee/mcp-kr-legislation) | target 카탈로그(`lawjosub`·`lsDelegated`·`lsAbrv`·`datDel`·`licbyl` 등), 목록/본문 endpoint 구분 |
| [legalize-kr/legalize-pipeline](https://github.com/legalize-kr/legalize-pipeline) | 법령 수집·정규화 파이프라인 아이디어 |
| [SeoNaRu/lexguard-mcp](https://github.com/SeoNaRu/lexguard-mcp), [herrozim-ship-it/yureong](https://github.com/herrozim-ship-it/yureong) | 인용(환각) 검증 UX — "검색 0건을 곧 폐지로 낙인하지 않는다"는 원칙 |
| [arnaudmiribel/streamlit-extras](https://github.com/arnaudmiribel/streamlit-extras) | 카드형 KPI 요약·상태 배지(pill) 등 Streamlit UI 조각 패턴 |
| [plotly/dash-sample-apps](https://github.com/plotly/dash-sample-apps) · [plotly/plotly.py](https://github.com/plotly/plotly.py) | 대시보드형 카드 배치, 트리맵·타임라인 차트 구성, Plotly 인터랙션 |
| [WestHealth/pyvis](https://github.com/WestHealth/pyvis) | 네트워크 그래프의 노드·엣지 표현(물리엔진 없이 좌표 계산으로 Plotly에 구현) |
| [google/diff-match-patch](https://github.com/google/diff-match-patch) · [rtfpessoa/diff2html](https://github.com/rtfpessoa/diff2html) | 단어 단위 diff 비교 원리와 추가(초록)·삭제(빨강 취소선) 렌더링 방식 |
| [PablocFonseca/streamlit-aggrid](https://github.com/PablocFonseca/streamlit-aggrid) | 표의 빠른 필터·검색 UX |
| [python-docx](https://github.com/python-openxml/python-docx) · [pypdf](https://github.com/py-pdf/pypdf) · [olefile](https://github.com/decalage2/olefile) · [openpyxl](https://openpyxl.readthedocs.io) | 문서 파싱·엑셀 출력 |
| [Streamlit](https://streamlit.io) | 웹 UI |

HWP/HWPX 파서는 외부 라이브러리 없이 표준 라이브러리(zipfile·xml·olefile·zlib)로 구현했습니다.

---

## 9. 변경 이력

### v3.1.0 (2026-12-15)
- **시각화 모듈 신설**(`lawcheck/charts.py`, Plotly): 검증 상태 도넛·수평 막대, 문서 내 언급 순위,
  **법령→조문 인용 트리맵**, **시행예정 D-day 타임라인**(임박도 색·오늘 기준선), **법률→시행령→시행규칙
  관계망**, **문서→법령→조문 인용 관계망**(외부 그래프 라이브러리 없이 좌표 계산)
- **UI 모듈 신설**(`lawcheck/ui.py`): 커스텀 CSS(KPI 카드·상태 배지 pill·카드 경계·표 가독성·
  빈 상태 안내), KPI 카드·범례·막대 목록, **신구법 단어 단위 Diff 뷰어**(추가 초록·삭제 빨강 취소선)
- **📈 대시보드 탭**: 최근 결과 요약 카드 + 차트 4종 + 상태 필터·빠른 검색·조치 항목 드릴다운
- 문서 검사·법령 조회·조문 검증·법령 체계 화면에 차트·관계망·Diff 삽입, HTML 보고서에
  KPI 카드·상태 분포·인용 순위·시행 임박도·Diff 반영
- `plotly` 의존성 추가(`requirements.txt`), `ruff.toml`로 정적 검사 기준 명시, 테스트 207개

### v3.0.0 (2026-12-15)
- 로직을 `lawcheck/` 패키지로 분리하고 단위 테스트 144개 추가
- **조문 검증 고도화**: 항·호·목 단위 인용 파싱, 항/호 불일치·삭제 조문·변경 표시 판정, 조문 본문 표시
- **법령 체계**: 법률→시행령→시행규칙 존재·시행일, 위임조문 3단비교, 위임법령 목록, 위임 표현 조문 힌트
- **신구 비교**: 직전 시행본을 자동 선택해 조문 단위로 비교(신설·삭제·변경), 법제처 신구법 대조표 연동
- **시행 예정 개정**: 시행일 오름차순 전체 목록 + D-day(이전 버전의 "가장 이른 1건만" 표시 개선)
- **폐지 보조 판단**: 삭제 데이터 목록(`datDel`) 확인, 내장 폐지·통합 사전
- **본문 키워드 검색**: 특정 문구가 조문에 든 법령 찾기
- **문서 입력**: 다중 파일·붙여넣기 동시 지원, 파일별 추출 결과, 인코딩 자동 판별, HTML/CSV 지원,
  docx 글상자·머리말, HWP 배포용 문서 미리보기 본문
- **결과 내보내기**: 엑셀 다중 시트(요약·법령·조문·시행예정·체계·신구비교), 상태 색상, 수식 인젝션 방지,
  Markdown·HTML 보고서, JSON 원본
- **통신 안정성**: 재시도·백오프·레이트리밋·메모리+디스크 캐시, 오류 원인별 안내, API 연결 진단
- **UI**: 탭 8개 재구성, 상태 필터, 요약 지표, 조치 필요 항목 상세, 샘플 문서 체험, 버전별 위젯 호환(`width`/`use_container_width`)

### v2.x
- 조문 일괄 검증, 법령 약칭/제명 변경 변환, 시행 예정 법령 확인(`law_utils.py` 분리)
- PDF 텍스트 추출, 검색 후보 전체 비교, 엑셀 3시트 내보내기, UI 대비·세션 상태 유지

---

## 10. 출처

- 원본: [catharina89/law-check-tool](https://github.com/catharina89/law-check-tool) (fork: [gmyang4u/law-check-tool](https://github.com/gmyang4u/law-check-tool))
- 법령 데이터: 법제처 국가법령정보센터 Open API
- 라이선스: 원 저장소의 조건을 따릅니다.
