# 실험 기록

실험 하나에 파일 하나. 왜 했고, 무엇이 나왔고, 그래서 무엇을 뜻하는지 적는다. 숫자만 모아 둔 표는 [docs/03](../docs/03_JETSON_ORIN_NANO.md), 원본 값은 [tools/bench/results](../tools/bench/results)에 있다.

## 목록

| 번호 | 실험 | 한 줄 결론 |
| --- | --- | --- |
| 01 | [FP16과 FP32 속도 비교](01_FP16과-FP32-속도-비교.md) | FP16이 1.7배 빠르다. FP16을 쓴다 |
| 02 | [전원 모드 25W와 MAXN_SUPER 비교](02_전원모드-25W와-MAXN_SUPER-비교.md) | 25W는 8% 느리고 전력은 10% 적다 |
| 03 | [30 FPS로 돌리면 추론이 느려진다](03_30FPS로-돌리면-추론이-느려진다.md) | 4.77ms가 아니라 16.33ms. 최대 속도로 실제 지연을 예측하면 틀린다 |
| 04 | [CPU 부하를 주고 10분 돌리기](04_CPU-부하를-주고-10분-돌리기.md) | 25W에서 10분 동안 느려지지 않았고 놓친 프레임도 없다 |
| 05 | [최악 조건으로 10분 돌리기](05_최악-조건으로-10분-돌리기.md) | MAXN_SUPER에서 열·과전류 문제는 없다. CPU가 꽉 차면 추론이 가끔 세 배쯤 늦어진다 |

## 다음 실험

| 질문 | 방법 | 상태 |
| --- | --- | --- |
| 카메라부터 결과 발행까지 33.3ms 안에 끝나나 | 카메라 + YOLO + ROS 2 | 안 함 |

## 모든 실험에 공통인 조건

- 보드: Jetson Orin Nano Super 개발 키트, JetPack 6.2.1 (L4T 36.4.4), TensorRT 10.3.0
- 모델: Ultralytics 공식 배포본 `yolo26n.onnx`, 입력 1x3x640x640
- 입력은 무작위 값이다. 카메라 읽기, 전처리, 후처리는 들어가지 않는다. 정확도는 재지 않았다
- 메모리를 볼 때는 VS Code 원격 창을 닫고 잰다. 원격 서버가 약 645MB를 쓰고 있었다

## 앱으로 하기 (명령어 없이)

바탕 화면의 **Jetson Lab**을 연다. 전원 모드 바꾸기, 측정, 결과 비교, 공유용 웹 페이지 만들기를 클릭으로 한다. 아래 명령과 같은 측정 코드를 쓴다.

- 처음 한 번만: `powershell -ExecutionPolicy Bypass -File tools\bench_app\install.ps1`을 실행하면 바탕 화면에 아이콘이 생긴다. SSH 키를 먼저 등록해야 한다 ([06](../docs/06_JETSON_SETUP.md))
- 전원 모드를 바꿀 때마다 보드 비밀번호를 묻는다. 저장하지 않는다
- 공유용 페이지는 `tools/bench_app/shared`에 파일 하나로 생긴다. 보드 주소와 계정은 들어가지 않는다. 파일을 보내거나 원하는 곳에 올린다

## 전원 모드 바꾸기

| 하고 싶은 것 | 어디서 | 명령 |
| --- | --- | --- |
| 보드에 접속 | 노트북 | `ssh <USER>@<IP>` |
| 지금 모드 확인 | 보드 | `nvpmodel -q` |
| **MAXN_SUPER로** | 보드 | `sudo nvpmodel -m 2` |
| **25W로** | 보드 | `sudo nvpmodel -m 1` |
| 접속하지 않고 바로 바꾸기 | 노트북 | `ssh -t <USER>@<IP> "sudo nvpmodel -m 2 && nvpmodel -q"` |

- 번호: 0 = 15W, 1 = 25W, 2 = MAXN_SUPER, 3 = 7W
- MAXN_SUPER는 클럭 제한을 푼 모드라 25W보다 위다
- 25W와 MAXN_SUPER 사이는 재부팅 없이 바뀌었다. 재부팅할지 물으면 `yes`

## 측정하기

노트북의 저장소 폴더에서 실행한다. 앞부분은 모두 같다.

```powershell
powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board <USER>@<IP> -Model yolo26n.onnx
```

| 하고 싶은 것 | 뒤에 붙일 것 |
| --- | --- |
| 최대 속도, 30초 | 없음 |
| 카메라처럼 30 FPS | `-Fps 30` |
| 30 FPS + CPU 4코어, 10분 | `-Fps 30 -CpuLoad 4 -Seconds 600` |
| 가장 나쁜 조건: 최대 속도 + CPU 6코어, 10분 | `-CpuLoad 6 -Seconds 600` |

측정하는 동안에는 전원 모드를 바꾸지 않고, VS Code로 보드에 접속하지 않는다.

## 새 실험 양식

```
# 번호. 제목
- 날짜 / 전원 모드 / 원본 결과 파일

## 한 줄 결론
## 왜 했나
## 어떻게 했나
## 결과
## 어떻게 해석하나
## 이 실험으로 말할 수 없는 것
```
