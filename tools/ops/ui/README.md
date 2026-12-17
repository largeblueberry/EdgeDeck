# 화면 코드

설치하거나 빌드할 것이 없다. 파일을 고치고 창을 닫았다가 다시 열면 바뀐다.

| 파일 | 하는 일 | Android로 치면 |
| --- | --- | --- |
| `index.html` | 무엇이 어디에 있나. 글자와 버튼의 뼈대 | layout XML |
| `style.css` | 색, 간격, 글자 크기 | themes, dimens |
| `main.js` | 상태를 한곳에 들고, 바뀌면 화면들을 다시 그린다. 버튼을 누르면 무엇을 할지 정한다 | Activity + ViewModel |
| `api.js` | `web.py`와 주고받기 | Repository |
| `parts.js` | 여러 화면이 함께 쓰는 작은 조각 | 공용 View |
| `screens/*.js` | 화면 하나씩. 받은 상태를 그리기만 한다 | Fragment |

흐름은 한 방향이다: `api.js` → `main.js`의 상태 → `screens/`의 `draw`. 화면은 서버를 직접 부르지 않는다.
문장과 판정은 여기서 만들지 않는다. `explain.py`가 만든 것을 보여 주기만 한다.
