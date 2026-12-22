"""새 창에서 도는 것. 보드 비밀번호는 여기서 ssh와 sudo가 직접 받고, 앱은 결과만 받는다(connect.py)."""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # 설치본의 Python은 이 폴더를 스스로 넣지 않는다

import connect
from errors import BoardError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("address")
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--has-key", action="store_true")
    args = parser.parse_args()
    print(f"\n  EdgeDeck: {args.address} 연결\n")
    if not args.has_key:
        print("  1. 처음 보는 보드면 yes를 입력하고 Enter를 누르세요.")
        print("  2. password가 나오면 보드 비밀번호를 넣으세요.")
        print("  3. [EdgeDeck]으로 시작하는 줄이 나오면 비밀번호를 한 번 더 넣으세요.")
    else:
        print("  [EdgeDeck]으로 시작하는 줄이 나오면 보드 비밀번호를 넣으세요.")
    print("\n  비밀번호는 입력해도 화면에 보이지 않습니다. 저장하지도 않습니다.\n", flush=True)
    try:
        result = connect.set_up(args.address, args.has_key)
    except BoardError as error:
        result = {"state": "failed", "message": str(error)}
    except KeyboardInterrupt:
        result = {"state": "failed", "message": connect.CANCELLED}
    except Exception as error:
        result = {"state": "failed", "message": f"연결하지 못했습니다. {type(error).__name__}: {error}"}
    connect.write_result(args.result, result)
    print("\n  " + result["message"].replace("\n", "\n  "), flush=True)
    if result["state"] == "done":
        time.sleep(2)
    else:
        input("\n  Enter를 누르면 창이 닫힙니다.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        pass
