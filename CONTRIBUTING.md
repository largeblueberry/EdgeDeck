# 같이 만들기

## 의견만 주고 싶다면

코드를 몰라도 됩니다. EdgeDeck의 **도움말과 의견** 화면에서 적고 **의견 복사**를 눌러 알려 준 사람에게 보내 주세요. GitHub 계정이 있으면 [Issues](https://github.com/largeblueberry/EdgeDeck/issues)에 바로 올려도 됩니다.

## 브랜치

| 브랜치 | 무엇 | 누가 받나 |
| --- | --- | --- |
| `main` | 확인을 마친 것. 배포 버튼과 앱 업데이트는 이것만 씁니다 | 모두 |
| `dev` | 다음에 `main`으로 갈 것을 모으는 곳 | 개발하는 사람 |
| `feat/...`, `fix/...` | 한 가지 작업 | 그 작업을 하는 사람 |

```
feat/... → (PR) → dev → 보드에서 시험 → (PR) → main → 모두에게 업데이트 알림
```

`main`에 들어간 것은 모든 사람의 노트북과 보드로 갑니다. 그래서 `main`에는 직접 push하지 말아 주세요.

## 코드를 고칠 때

1. 저장소에 쓸 권한이 없으면 GitHub에서 Fork한 뒤 그것을 clone하세요
2. `dev`에서 새 브랜치를 만드세요

   ```powershell
   git switch dev
   git pull
   git switch -c feat/무엇을-하는지
   ```

3. 고친 다음 시험을 돌리세요. 보드가 없어도 됩니다

   ```powershell
   python -m unittest discover targets/jetson/tests
   python -m unittest discover tools/ops/tests
   ```

4. `targets/`를 고쳤으면 커밋한 뒤 자기 보드에서 시험하세요. 여럿이 쓰는 보드라면 먼저 알려 주세요

   ```powershell
   python tools/ops/ops.py deploy --trial
   ```

   화면에 "시험 버전"이라고 나옵니다. 끝나면 배포 버튼을 눌러 `main`으로 돌아가세요
5. `dev`로 PR을 열어 주세요. 무엇이 불편했고, 무엇을 바꿨고, 어떻게 확인했는지 적어 주세요

## `dev`를 `main`으로 합칠 때 (관리하는 사람)

- 보드에서 10분 넘게 돌려 보고 실행 기록에 이상이 없는지 확인하세요
- GitHub에서 **Create a merge commit**으로 합치세요. Squash나 Rebase로 합치면 같은 내용이 두 브랜치에서 다른 커밋이 되어 다음에 합칠 때 충돌합니다
- 나눠 주는 변경이면 `tools/ops/VERSION`의 번호를 올리세요. 사람이 읽는 번호입니다. 잊어도 어느 앱이 더 새것인지는 Git으로 판단하지만, 화면에는 같은 번호로 보입니다

## 앱 버전과 배포

배포할 때 보드에서 도는 배포 과정(`board_side.py`)은 **누른 사람의 노트북에 있는 것**입니다. 로봇 코드는 언제나 GitHub의 `main`에서 갑니다. 그래서 오래된 앱이 새 로봇 코드를 올리는 일이 생길 수 있습니다.

- 배포 기록에는 어느 앱 버전으로 배포했는지 남습니다. 이 보드에 더 새 앱으로 배포한 적이 있으면 배포 전에 한 번 묻습니다. 막지는 않습니다. 인터넷이 없는 현장에서도 급한 배포는 할 수 있어야 합니다
- **배포 방식을 바꿨다면** `targets/<대상>/program.json`에 `"min_app": "새 앱 번호"`를 적으세요. 그보다 오래된 앱은 그 코드를 배포하지 못합니다. 예: 배포 전 안전 검사를 새로 넣었을 때 (`robot/program.json`은 `0.7.1` 이하 구버전 앱에 업데이트 안내를 띄우기 위한 호환용 파일입니다)
- 멈추기, 되돌리기, 다시 시작은 앱 버전과 상관없이 언제나 됩니다

## 어디를 고치나

- 화면: [`tools/ops/ui`](tools/ops/ui/README.md)
- 자주 묻는 것: [`docs/FAQ.md`](docs/FAQ.md). 고치면 앱 화면도 바뀝니다
- 보드에서 도는 프로그램: `targets/` (`targets/jetson/`, `targets/common/` 등). 하는 일이 바뀌면 해당 폴더의 `ABOUT.md`도, 필요한 것이 바뀌면 `program.json`도 같이 고쳐 주세요

## 라이선스

보낸 코드는 이 저장소와 같은 [Apache License 2.0](LICENSE)으로 쓰입니다. 다른 곳에서 가져온 코드가 있으면 PR에 출처와 라이선스를 적어 주세요
