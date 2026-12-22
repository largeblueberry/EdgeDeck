"""노트북의 VS Code로 보드 안의 폴더를 연다. 편집기는 만들지 않고, 이미 있는 VS Code와 Remote - SSH 확장을 부르기만 한다."""
import json
import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote

from errors import BoardError

EXTENSION = "ms-vscode-remote.remote-ssh"
HOME_PAGE = "https://code.visualstudio.com"


def find_editor():
    """Code.exe의 위치. 없으면 None.

    code 명령(code.cmd)은 쓰지 않는다. cmd가 인자를 다시 해석해서, 보드가 알려 준 폴더 이름의 기호가 명령이 될 수 있다.
    """
    places = [Path(os.environ[name], *rest, "Microsoft VS Code", "Code.exe")
              for name, rest in (("LOCALAPPDATA", ["Programs"]), ("ProgramFiles", [])) if os.environ.get(name)]
    command = shutil.which("code")  # 다른 곳에 설치했을 때: <설치 폴더>/bin/code.cmd
    if command:
        places.append(Path(command).parent.parent / "Code.exe")
    return next((place for place in places if place.is_file()), None)


def has_remote_ssh(folder=None):
    """Remote - SSH 확장이 있는가. 목록을 읽지 못하면 있다고 본다. 없으면 VS Code가 스스로 알린다."""
    listed = (folder or Path.home() / ".vscode" / "extensions") / "extensions.json"
    try:
        return any(item["identifier"]["id"].lower() == EXTENSION for item in json.loads(listed.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return False  # 확장을 하나도 설치하지 않았다
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return True


def folder_uri(address, folder):
    return f"vscode-remote://ssh-remote+{quote(address, safe='@')}{quote(folder)}"


def require_editor():
    """열 준비가 됐으면 Code.exe의 위치. 아니면 무엇을 하면 되는지 말한다. 확장이 없으면 설치 화면까지 열어 준다."""
    editor = find_editor()
    if editor is None:
        raise BoardError(f"이 노트북에 VS Code가 없습니다. {HOME_PAGE} 에서 설치한 뒤 다시 누르세요.")
    if not has_remote_ssh():
        launch([str(editor), "--open-url", "--", f"vscode:extension/{EXTENSION}"])
        raise BoardError("VS Code에 'Remote - SSH' 확장이 필요합니다. 방금 연 VS Code 창에서 설치(Install)를 누른 뒤 여기서 다시 누르세요.")
    return editor


def open_folder(editor, address, folder):
    launch([str(editor), "--folder-uri", folder_uri(address, folder)])


def launch(command):
    # VS Code는 이 앱보다 오래 산다. 출력을 이어 두지 않는다
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
