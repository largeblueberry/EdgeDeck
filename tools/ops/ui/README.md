# 화면 코드

설치하거나 빌드할 것이 없습니다. 파일을 고치고 창을 닫았다가 다시 열면 바뀝니다.

| 파일 | 하는 일 | Android로 치면 |
| --- | --- | --- |
| `index.html` | 무엇이 어디에 있나. 글자와 버튼의 뼈대 | layout XML |
| `style.css` | 색, 간격, 글자 크기 | themes, dimens |
| `theme.js` | 밝은 화면(기본)과 어두운 화면 전환 | AppCompatDelegate의 야간 모드 |
| `main.js` | 상태를 한곳에 들고, 바뀌면 화면들을 다시 그립니다. 버튼을 누르면 무엇을 할지 정합니다 | Activity + ViewModel |
| `api.js` | `web.py`와 주고받기 | Repository |
| `parts.js` | 여러 화면이 함께 쓰는 작은 조각 | 공용 View |
| `connection.js` | 보드와 연결이 끊긴 때와 돌아온 때 | ConnectivityManager 콜백 |
| `chart.js` | 실행 하나의 속도 그래프와 멈추기 전 60초 | 커스텀 View |
| `screens/*.js` | 화면 하나씩. 받은 상태를 그리기만 합니다 | Fragment |

흐름은 한 방향입니다: `api.js` → `main.js`의 상태 → `screens/`의 `draw`. 화면은 서버를 직접 부르지 않습니다. 예외는 보드 상태와 상관없이 스스로 끝나는 것들입니다: `ask.js`(창), `update.js`(위쪽 알림), `help.js`(도움말), 보고서 저장.
문장과 판정은 여기서 만들지 않습니다. `explain.py`(지금 상태, 멈춘 이유)와 `analyze.py`(실행 하나의 전체 분석), `ending.py`(멈추기 전 60초와 근거)가 만든 것을 보여 주기만 합니다.
모두 사실만 말합니다. AI에게 넘길 글은 `handoff.py`가 만들고, 복사와 터미널이 같은 글을 씁니다.
