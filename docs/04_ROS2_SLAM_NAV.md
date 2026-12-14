# ROS 2 / SLAM / Navigation

## 왜 이 순서인가

- 다음 프로젝트 주제가 ROS 2, SLAM, Navigation이라 이것은 욕심이 아니라 핵심이다.
- `rosbag`(센서 데이터를 녹화했다가 그대로 재생)은 현장 디버깅의 업계 표준 도구다. 현장에 다시 가지 않고 같은 장면을 반복해서 본다.
- Foxglove는 "눈으로 보고 싶었던 디버그 화면"을 이미 만들어 둔 도구다. Android로 비유하면 Logcat과 Layout Inspector를 처음부터 갖고 시작하는 것.

## Nav2 구조 (센서와 무관)

지도 → 위치 추정 → 경로 계획 → 장애물 지도(costmap) → 제어.
센서가 무엇이든 이 구조는 같다. 그래서 센서 답을 받기 전에도 Nav2, ROS 2 기초, rosbag, 배포·로그는 그대로 진행한다.

## SLAM: 센서에 따라 갈라진다

| 센서 | SLAM | 준비 |
| --- | --- | --- |
| 2D LiDAR (가장 흔함) | slam_toolbox | **기본값.** TurtleBot 시뮬레이션이 이 구성 |
| 스테레오·깊이 카메라 | Visual SLAM (Isaac ROS Visual SLAM, RTAB-Map 등) | 카메라로 확정되면 3주차에 전환 |

LiDAR로 시뮬레이션을 먼저 해 두면, 카메라로 바뀌어도 SLAM 부분만 갈아 끼운다.

## 학습 사다리

| 단계 | 할 일 | 완료 기준 |
| --- | --- | --- |
| 0 | ROS 2 Humble 설치(또는 컨테이너), 토픽·노드·launch 튜토리얼 | talker/listener, 내 노드 1개 launch로 실행 |
| 1 | Gazebo + TurtleBot 시뮬레이션, Nav2로 목표 지점 이동 | 시뮬레이션 지도에서 목표 지점 도착 |
| 1 | 시뮬레이션에서 slam_toolbox로 지도 만들기 | 지도 저장 → 그 지도로 Nav2 이동 |
| 2 | 녹화 파일(rosbag) 재생으로 SLAM, Foxglove로 보기 | 같은 녹화로 같은 지도 재현 |
| 3 | Jetson 위에서 같은 스택 실행, 부하 측정 | 메모리·CPU·GPU·전력 모드별 표 |
| 4 | 실제 센서·로봇 (제공 시) | 실제 공간 지도 + 이동 |

## 안전 관점에서 미리 볼 것

- 안전 채널(AI 없이 멈추는 층)과 성능 채널(AI) 분리가 Nav2에서 어디에 해당하는지: costmap, 속도 제한, collision monitor 같은 기능.
- AI 감지 결과는 "보수적인 쪽(감속·정지)"으로만 혼자 영향을 주게 연결하는 방법.
