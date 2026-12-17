# 결정·막힘 기록

무엇이 막혔고, 어떤 선택지가 있었고, 왜 그걸 골랐는지. 결과가 틀렸어도 지우지 않고 "결과"에 적는다.

## 양식

```
### YYYY-MM-DD 제목
- 상황 / 막힌 것:
- 선택지:
- 고른 것과 이유:
- 결과 (나중에 채움):
```

---

### 2026-12-16 보드·로봇을 AI 에이전트와 연결하는 방법 (MCP를 쓸지)
- 상황 / 막힌 것: 처음부터 다 만들지 않고, 이미 있는 것을 연결해 개발 생산성을 높이고 싶다. 하드웨어용 MCP 서버가 쓸 만한지 조사했다 (GitHub 활동과 README 기준, 설치 전).
- 선택지:
  - 보드 전용 MCP: [jetson-mcp](https://github.com/Zalmotek/jetson-mcp)(보드·버전 정보만 읽음), [jetsonMCP](https://github.com/ajeetraina/jetsonMCP)(비밀번호 없는 sudo 전체 권한 필요). 둘 다 2025년 이후 업데이트 없음
  - [ssh-mcp](https://github.com/tufantunc/ssh-mcp): 명령 분류·승인·기록 기능이 있는 범용 SSH
  - MCP 없이 SSH: 코딩 에이전트가 터미널에서 `ssh <보드> <명령>`을 바로 실행
  - [ros-mcp-server](https://github.com/robotmcp/ros-mcp-server): rosbridge만 추가하면 ROS 2 토픽·서비스·파라미터를 읽고 조작. 활발히 업데이트됨
  - [Foxglove MCP](https://docs.foxglove.dev/docs/agents/mcp-server): 데스크톱 앱에 연 기록을 분석
- 고른 것과 이유:
  - 보드(Jetson·Raspberry Pi)는 **MCP 없이 SSH**. 추가 설치가 없고, 전용 MCP는 관리가 멈췄거나 권한 요구가 크다
  - ROS 2는 **ros-mcp-server를 1순위로 시험**. 읽기 위주로 시작하고, 로봇을 움직이는 명령은 사람이 매번 승인한다
  - ssh-mcp는 승인·기록이 필요해지면, Foxglove MCP는 rosbag을 다룰 때 다시 본다
  - MCP는 요청할 때 답하는 구조라 **실시간 제어와 안전 정지에는 쓰지 않는다**
- 결과 (나중에 채움):

### 2026-12-16 모니터 없이 Jetson Orin Nano 초기 설정하기 (JetPack 6.2.1)
- 상황 / 막힌 것: 첫 부팅에서 계정을 만들어야 SSH를 쓸 수 있는데, 바로 쓸 모니터가 없었다. USB-C 직렬 연결로 초기 설정을 시작했지만 두 가지에서 막혔다.
  - 설정 중 Wi-Fi 연결이 `Failure of key exchange and association`으로 실패. 두 번째에는 입력한 비밀번호를 화면에서 확인했는데도 같은 오류
  - 직렬 통신이 도중에 응답을 멈추고 `System configuration setup wasn't completed`가 뜸. 전원을 다시 켜고 처음부터 해야 했다
- 선택지:
  - 모니터를 기다린다: 확실하지만 시작이 늦어진다
  - USB-C 직렬로 계속한다: 추가 장비가 없지만 통신이 끊길 수 있다
  - Wi-Fi를 초기 설정에서 끝낸다 / 건너뛰고 로그인 후 `nmcli`로 연결한다
- 고른 것과 이유:
  - **USB-C 직렬로 계속**. SD 카드를 다시 굽지 않고 재시도할 수 있고, 또 끊기면 모니터로 바꾸기로 기준을 정했다
  - **Wi-Fi는 건너뛰고 로그인 후 연결**. 초기 설정에서 막히면 전체를 다시 해야 하지만, 로그인 후에는 명령만 다시 치면 되고 로그도 볼 수 있다
  - 건너뛰는 방법: 케이블을 꽂지 않은 유선 포트 선택 → 자동 설정 실패 → `Do not configure the network at this time`
- 결과:
  - 세 번째 시도에서 초기 설정 완료. 로그인 후 `nmcli`로는 같은 비밀번호로 한 번에 연결됐다. 고정 IP로 바꾼 뒤 SSH로 작업한다
  - 확인한 버전: L4T 36.4.4, Ubuntu 22.04.5, CUDA 12.6.68. 전원 모드 MAXN_SUPER. 펌웨어 업데이트 없이 부팅됐다
  - 원인은 둘 다 확정하지 못했다. Wi-Fi는 비밀번호가 아니라 초기 설정 프로그램 쪽 문제로 추정한다. 통신이 끊긴 동안에도 보드의 USB 저장 장치는 읽혔으므로, 보드 전체가 멈춘 것은 아니었다
  - 배운 것: 처음 켜고 시각이 동기화되면서 시계가 크게 바뀌면 `sudo` 인증이 풀릴 수 있다 (추정). 자동화 스크립트는 시각 동기화를 먼저 확인한다

### 2026-12-16 VS Code Remote-SSH가 포트 오류로 연결되지 않음
- 상황 / 막힌 것: 터미널의 `ssh`는 되는데 VS Code만 `Failed to find a free local port`(`listen EFAULT 127.0.0.1`)로 실패. 노트북을 재부팅해도 같았다
- 선택지: 의심되는 보안 프로그램을 하나씩 지운다 / 동시에 떠 있는 접속을 줄인다
- 고른 것과 이유: 터미널로 접속한 SSH와 VS Code가 따로 접속한 SSH가 경쟁하는 것은 아닐까 의심했다. 프로그램을 지우는 것보다 싸고 되돌리기 쉬워서 먼저 시도했다
  - 터미널 접속을 닫고, VS Code 설정 `remote.SSH.enableDynamicForwarding`을 껐다
- 결과: 연결됨. 확인해 보니 SSH 창을 켜 두면 포트 열기 실패가 300번 중 5번에서 43번으로 늘었다
  - 왜 늘어나는지는 모른다. 같은 포트를 두고 다툰 것은 아니다 (오류 종류가 다르다). 그 사이 VS Code도 업데이트됐다
  - 앞으로 보드 명령은 VS Code 안의 터미널에서 실행한다. 다시 안 되면 열어 둔 SSH 창부터 닫는다
