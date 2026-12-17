# 같이 만들기

## 의견만 주고 싶다면

코드를 몰라도 된다. Jetson Ops의 **도움말과 의견** 화면에서 적고 **의견 복사**를 눌러 알려 준 사람에게 보낸다. GitHub 계정이 있으면 [Issues](https://github.com/largeblueberry/JetsonNavPrep/issues)에 바로 올려도 된다.

## 브랜치

| 브랜치 | 무엇 | 누가 받나 |
| --- | --- | --- |
| `main` | 확인을 마친 것. 배포 버튼과 앱 업데이트는 이것만 쓴다 | 모두 |
| `dev` | 다음에 `main`으로 갈 것을 모으는 곳 | 개발하는 사람 |
| `feat/...`, `fix/...` | 한 가지 작업 | 그 작업을 하는 사람 |

```
feat/... → (PR) → dev → 보드에서 시험 → (PR) → main → 모두에게 업데이트 알림
```

`main`에 들어간 것은 모든 사람의 노트북과 보드로 간다. 그래서 `main`에는 직접 push하지 않는다.

## 코드를 고칠 때

1. 저장소에 쓸 권한이 없으면 GitHub에서 Fork한 뒤 그것을 clone한다
2. `dev`에서 새 브랜치를 만든다

   ```powershell
   git switch dev
   git pull
   git switch -c feat/무엇을-하는지
   ```

3. 고치고 시험을 돌린다. 보드가 없어도 된다

   ```powershell
   python -m unittest discover robot/tests
   python -m unittest discover tools/ops/tests
   ```

4. `robot/`을 고쳤으면 커밋한 뒤 자기 보드에서 시험한다. 여럿이 쓰는 보드라면 먼저 알린다

   ```powershell
   python tools/ops/ops.py deploy --trial
   ```

   화면에 "시험 버전"이라고 나온다. 끝나면 배포 버튼으로 `main`으로 돌아간다
5. `dev`로 PR을 연다. 무엇이 불편했고, 무엇을 바꿨고, 어떻게 확인했는지 적는다

## `dev`를 `main`으로 합칠 때 (관리하는 사람)

- 보드에서 10분 넘게 돌려 보고 실행 기록에 이상이 없는지 본다
- GitHub에서 **Create a merge commit**으로 합친다. Squash나 Rebase로 합치면 같은 내용이 두 브랜치에서 다른 커밋이 되어 다음에 합칠 때 충돌한다

## 어디를 고치나

- 화면: [`tools/ops/ui`](tools/ops/ui/README.md)
- 자주 묻는 것: [`docs/FAQ.md`](docs/FAQ.md). 고치면 앱 화면도 바뀐다
- 보드에서 도는 프로그램: `robot/`. 하는 일이 바뀌면 `robot/ABOUT.md`도 같이 고친다
