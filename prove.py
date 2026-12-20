"""在本机让三个Ollama Agent协作证明矩阵定理。"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Callable, Optional
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


from theorems import DEFAULT_THEOREM_ID, THEOREMS, TheoremSpec, get_theorem


ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / ".tools"
HOST = f"{platform.system()}-{platform.machine()}"
PACKAGED_HOST = "Darwin-arm64"
LAKE_ROOT = ROOT if HOST == PACKAGED_HOST else TOOLS / "hosts" / HOST
EXE = ".exe" if os.name == "nt" else ""
MODEL = "qwen2.5-coder:3b"
ADDRESS = "127.0.0.1:11435"
BASE_URL = f"http://{ADDRESS}"
DEFAULT_THEOREM = get_theorem()
IMPORT = DEFAULT_THEOREM.import_stmt
STATEMENT = DEFAULT_THEOREM.statement
LEMMA_NAMES = DEFAULT_THEOREM.lemma_names
ORDERS = DEFAULT_THEOREM.arg_orders
LEAN_FILENAMES = frozenset(spec.output_filename for spec in THEOREMS.values())
ALLOWED_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
Emitter = Optional[Callable[[dict], None]]


def event(emit: Emitter, kind: str, **data) -> None:
    if emit is not None:
        emit({"type": kind, **data})


def stage(emit: Emitter, name: str, **data) -> None:
    event(emit, "stage", stage=name, **data)


def status(emit: Emitter, message: str) -> None:
    if emit is None:
        print(message, flush=True)
    else:
        event(emit, "log", message=message)


@dataclass(frozen=True)
class Candidate:
    lemma: str
    order: str

    @property
    def tactic(self) -> str:
        return f"exact {self.lemma} {self.order}"

    @classmethod
    def from_json(cls, data: dict, spec: TheoremSpec | None = None) -> Candidate:
        spec = spec or DEFAULT_THEOREM
        if not isinstance(data, dict) or data.keys() != {"lemma", "order"}:
            raise ValueError("证明候选必须恰好包含lemma和order。")
        if data["lemma"] not in spec.lemma_names or data["order"] not in spec.arg_orders:
            raise ValueError("证明候选使用了模板外的引理或参数。")
        return cls(data["lemma"], data["order"])


def object_schema(**fields: dict) -> dict:
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LocalOllama:
    def __init__(self, model: str) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9_.:/-]+", model) or model.endswith("-cloud"):
            raise ValueError("请使用已下载的本地Ollama模型。")
        self.model = model
        self.opener = build_opener(ProxyHandler({}), NoRedirects())

    def request(self, path: str, data: dict | None = None, timeout: int = 90) -> dict:
        body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
        req = Request(BASE_URL + path, data=body, headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            raw = exc.read(5000).decode(errors="replace")
            try:
                details = str(json.loads(raw).get("error", "请求失败"))
            except (ValueError, AttributeError):
                details = raw
            details = re.sub(r'https?://[^\s"\\]+', "<下载地址>", details)
            raise RuntimeError(f"Ollama HTTP {exc.code} {details}") from exc

    def ask(self, system: str, task: dict, schema: dict) -> dict:
        response = self.request("/api/chat", {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(task, ensure_ascii=False)},
            ],
            "format": schema,
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "seed": 42, "num_ctx": 3072, "num_predict": 160},
            "keep_alive": "5m",
        })
        answer = json.loads(response["message"]["content"])
        if not isinstance(answer, dict):
            raise ValueError("Ollama未返回预期的JSON对象。")
        return answer


@contextmanager
def ollama_server(client: LocalOllama):
    process = None
    completed = False
    log_path = TOOLS / "ollama.log"
    try:
        try:
            version = client.request("/api/version", timeout=1)
        except (URLError, TimeoutError, socket.timeout):
            binary = ollama_binary()
            env = {
                **os.environ,
                "OLLAMA_HOST": ADDRESS,
                "OLLAMA_MODELS": str(TOOLS / "models"),
                "OLLAMA_NO_CLOUD": "1",
            }
            with log_path.open("wb") as log:
                process = subprocess.Popen(
                    [str(binary), "serve"], cwd=ROOT, env=env,
                    stdout=log, stderr=subprocess.STDOUT,
                )
            for _ in range(60):
                if process.poll() is not None:
                    raise RuntimeError(f"Ollama启动失败，请查看{log_path}。")
                try:
                    version = client.request("/api/version", timeout=1)
                    break
                except (URLError, TimeoutError, socket.timeout):
                    time.sleep(0.25)
            else:
                raise RuntimeError(f"Ollama启动超时，请查看{log_path}。")
        yield version["version"]
        completed = True
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if completed and process is not None:
            log_path.unlink(missing_ok=True)


def proof_source(candidate: Candidate, spec: TheoremSpec | None = None) -> str:
    spec = spec or DEFAULT_THEOREM
    return (
        f"{spec.import_stmt}\n\nset_option warningAsError true\n\nuniverse u\n\n"
        f"{spec.statement} := by\n  {candidate.tactic}\n\n#print axioms {spec.lean_name}\n"
    )


def import_model(source: Path, model: str) -> None:
    source = source.resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".gguf":
        raise ValueError("请提供一个本机GGUF文件。")
    with tempfile.TemporaryDirectory(prefix="import-", dir=TOOLS) as directory:
        staging = Path(directory)
        weights = staging / "model.gguf"
        if os.name == "nt":
            try:
                os.link(source, weights)
            except OSError:
                shutil.copyfile(source, weights)
        else:
            weights.symlink_to(source)
        modelfile = staging / "Modelfile"
        modelfile.write_text("FROM ./model.gguf\n", encoding="utf-8")
        subprocess.run(
            [ollama_binary(), "create", model, "-f", str(modelfile)],
            cwd=ROOT, env={**os.environ, "OLLAMA_HOST": ADDRESS},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
            errors="replace", timeout=300, check=True,
        )


def ollama_binary() -> str:
    bundled = TOOLS / "ollama" / "ollama"
    if HOST == PACKAGED_HOST and bundled.is_file():
        return str(bundled)
    executable = shutil.which("ollama")
    if executable:
        return executable
    if os.name == "nt":
        location = os.getenv("LOCALAPPDATA")
        if location:
            installed = Path(location) / "Programs" / "Ollama" / "ollama.exe"
            if installed.is_file():
                return str(installed)
    if platform.system() == "Darwin":
        installed = Path("/Applications/Ollama.app/Contents/Resources/ollama")
        if installed.is_file():
            return str(installed)
    raise RuntimeError("当前电脑缺少可用的Ollama，请按README安装当前系统的版本。")


def lake(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    elan_home = TOOLS / "elan"
    lake_name = f"lake{EXE}"
    bundled = elan_home / "bin" / lake_name
    if HOST == PACKAGED_HOST and bundled.is_file():
        env["ELAN_HOME"] = str(elan_home)
        env["PATH"] = f"{elan_home / 'bin'}{os.pathsep}{env.get('PATH', '')}"
        executable = str(bundled)
    else:
        executable = shutil.which(lake_name)
        installed = Path.home() / ".elan" / "bin" / lake_name
        if not executable and installed.is_file():
            executable = str(installed)
        if not executable:
            raise RuntimeError("当前电脑缺少Lean/Lake，请按README安装Lean工具链。")
    env["MATHLIB_CACHE_DIR"] = str(TOOLS / "mathlib-cache" / HOST)
    env["MATHLIB_NO_CACHE_ON_UPDATE"] = "1"
    return subprocess.run(
        [executable, *args], cwd=LAKE_ROOT, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        errors="replace", timeout=timeout, check=False,
    )


def lean(*args: str) -> subprocess.CompletedProcess[str]:
    return lake("env", "lean", *args)


def prepare_lean(work: Path, emit: Emitter = None) -> None:
    stage(emit, "prepare_lean", phase="started")
    if LAKE_ROOT != ROOT:
        LAKE_ROOT.mkdir(parents=True, exist_ok=True)
        for name in ("lean-toolchain", "lakefile.toml", "lake-manifest.json"):
            target = LAKE_ROOT / name
            if not target.exists():
                shutil.copyfile(ROOT / name, target)
    probe = work / "CheckEnvironment.lean"
    probe.write_text(f"{IMPORT}\n", encoding="utf-8")
    result = lean(str(probe))
    if result.returncode == 0:
        stage(emit, "prepare_lean", phase="passed")
        return
    status(emit, "正在为当前系统准备mathlib，首次使用可能需要联网。")
    if not (LAKE_ROOT / ".lake" / "packages" / "mathlib").is_dir():
        result = lake("update", timeout=900)
        if result.returncode:
            raise RuntimeError(f"安装Lean依赖失败。\n{result.stdout}")
    expected = json.loads((ROOT / "lake-manifest.json").read_text(encoding="utf-8"))
    actual = json.loads((LAKE_ROOT / "lake-manifest.json").read_text(encoding="utf-8"))
    if expected["packages"] != actual["packages"]:
        raise RuntimeError("当前电脑的mathlib依赖与项目锁定版本不同。")
    result = lake("exe", "cache", "get", "Mathlib.Data.Matrix.Mul", timeout=900)
    if result.returncode:
        raise RuntimeError(f"准备mathlib缓存失败。\n{result.stdout}")
    result = lean(str(probe))
    if result.returncode:
        raise RuntimeError(f"Lean环境验证失败。\n{result.stdout}")
    shutil.rmtree(TOOLS / "mathlib-cache" / HOST, ignore_errors=True)
    stage(emit, "prepare_lean", phase="passed")


def verify(path: Path, emit: Emitter = None) -> dict:
    result = lean(str(path))
    event(emit, "log", message=result.stdout.strip().replace(f"{path.parent}{os.sep}", ""))
    axioms = None
    if result.returncode == 0:
        found = re.search(r"depends on axioms:\s*\[([^\]]*)\]", result.stdout)
        if found is not None:
            axioms = [item.strip() for item in found[1].split(",") if item.strip()]
        elif "does not depend on any axioms" in result.stdout:
            axioms = []
    return {
        "passed": result.returncode == 0 and axioms is not None and set(axioms) <= ALLOWED_AXIOMS,
        "exit_code": result.returncode,
        "axioms": axioms,
        "diagnostic": result.stdout.strip(),
    }


def read_lean_signatures(work: Path, spec: TheoremSpec = DEFAULT_THEOREM) -> str:
    probe = work / "CheckLemmas.lean"
    checks = "\n".join(f"#check @{name}" for name in spec.lemma_names)
    probe.write_text(f"{spec.import_stmt}\n{checks}\n", encoding="utf-8")
    result = lean(str(probe))
    if result.returncode:
        raise RuntimeError(f"查询mathlib引理失败。\n{result.stdout}")
    return result.stdout.strip()


def explain(record: dict, candidate: Candidate, spec: TheoremSpec = DEFAULT_THEOREM) -> str:
    first = record["checks"][0]
    if first["passed"]:
        trial = "首轮候选通过Lean校验。"
    else:
        origin = spec.fault_explanation if record["fault_injected"] else "Lean判定首轮模型候选有误。"
        trial = (
            f"{origin}送检命令为 `{first['tactic']}`。"
            f"Lean返回退出码{first['exit_code']}和完整诊断。"
            f"修正Agent读取诊断后，经{len(record['checks']) - 1}轮修正得到通过的命令。"
        )
    return f"""# {spec.name}

## 逐元素证明

{spec.math_markdown}

Lean用带维度参数的有限下标类型表示矩阵的行列。逐元素等式对所有下标成立即得到矩阵等式。

## Lean验证与Agent记录

检索Agent读取mathlib中实际存在的引理签名，选择了 `{record['retrieval']['lemma']}`。证明Agent生成首轮命令 `{record['generated']['tactic']}`。{trial}

最终证明采用 `{candidate.tactic}`。程序使用同一题目重新编译待导出的文件，Lean退出码为{record['recheck']['exit_code']}。引理查询、原始诊断和每轮验证结果见[运行记录](运行记录.json)。

在项目根目录运行 `python3 prove.py --check-export` 可以再次验证导出文件。轨迹中的模型为 `{record['model']}`，Ollama版本为 `{record['ollama_version']}`。
"""


def exported_lean_filename(record: dict | None = None) -> str:
    filename = (record or {}).get("output_filename")
    if isinstance(filename, str) and filename in LEAN_FILENAMES:
        return filename
    return DEFAULT_THEOREM.output_filename


def read_export_record(output: Path) -> dict | None:
    path = output / "运行记录.json"
    try:
        if not path.is_symlink():
            record = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(record, dict):
                return record
    except (OSError, ValueError):
        pass
    return None


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@contextmanager
def project_lock():
    TOOLS.mkdir(exist_ok=True)
    with (TOOLS / "run.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                if lock.tell() == 0:
                    lock.write(b"0")
                    lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("本项目已有一个Ollama任务在运行。") from None
        yield


def prove(
    client: LocalOllama, version: str, model_digest: str, work: Path,
    inject_fault: bool, emit: Emitter = None, spec: TheoremSpec = DEFAULT_THEOREM,
) -> dict:
    manifest = json.loads((ROOT / "lake-manifest.json").read_text(encoding="utf-8"))
    mathlib = next(package for package in manifest["packages"] if package["name"] == "mathlib")
    candidates = (Candidate(lemma, order) for lemma in spec.lemma_names for order in spec.arg_orders)
    options = {candidate.tactic: candidate for candidate in candidates}
    lemma_field = {"type": "string", "enum": list(spec.lemma_names)}
    candidate_schema = object_schema(lemma=lemma_field, order={"type": "string", "enum": list(spec.arg_orders)})
    record = {
        "theorem_id": spec.id,
        "theorem_name": spec.name,
        "output_filename": spec.output_filename,
        "goal": spec.statement,
        "candidate_commands": list(options),
        "model": client.model,
        "model_digest": model_digest,
        "ollama_version": version,
        "lean_version": lean("--version").stdout.strip(),
        "mathlib_commit": mathlib["rev"],
        "checks": [],
        "fault_requested": inject_fault,
        "fault_injected": False,
    }
    log = work / "运行记录.json"
    try:
        stage(emit, "read_signatures", phase="started")
        signatures = read_lean_signatures(work, spec)
        context = {"goal": spec.statement, "lean_signatures": signatures}
        record["lean_signatures"] = signatures
        stage(emit, "read_signatures", phase="passed", signatures=signatures)
        stage(emit, "retrieval", phase="started")
        retrieval = client.ask(
            "You are the retrieval agent. Select the theorem that directly proves the goal "
            "from the Lean signatures provided. Return the lemma name in JSON.",
            context, object_schema(lemma=lemma_field),
        )
        if retrieval.keys() != {"lemma"} or retrieval["lemma"] not in spec.lemma_names:
            raise ValueError("检索Agent返回了未登记的引理。")
        record["retrieval"] = retrieval
        stage(emit, "retrieval", phase="passed", **retrieval)
        status(emit, f"检索Agent选中 {retrieval['lemma']}")

        stage(emit, "proof_generated", phase="started")
        candidate = Candidate.from_json(client.ask(
            "You are the proof agent. Construct one Lean exact command using the selected lemma "
            "and choose the order of the term arguments. The arguments are the input matrices "
            "in the lemma signature. Choose one of the argument orders allowed by the schema.",
            {**context, "selected_lemma": retrieval["lemma"]}, candidate_schema,
        ), spec)
        record["generated"] = {**asdict(candidate), "tactic": candidate.tactic}
        stage(emit, "proof_generated", phase="passed", **record["generated"])
        status(emit, f"证明Agent生成 {candidate.tactic}")

        if inject_fault:
            candidate = Candidate(spec.fault_lemma, spec.fault_order)
            record["fault_injected"] = True
            record["fault_explanation"] = spec.fault_explanation
            stage(emit, "fault_injected", tactic=candidate.tactic, explanation=spec.fault_explanation)
            status(emit, f"故障注入，送检 {candidate.tactic}")

        for attempt in range(len(options)):
            trial = work / f"Candidate{attempt + 1}.lean"
            trial.write_text(proof_source(candidate, spec), encoding="utf-8")
            stage(emit, "lean_check_start", attempt=attempt + 1, tactic=candidate.tactic)
            checked = verify(trial, emit)
            checked["diagnostic"] = checked["diagnostic"].replace(f"{work}{os.sep}", "")
            record["checks"].append({"tactic": candidate.tactic, **checked})
            save_json(log, record)
            stage(emit, "lean_check_result", attempt=attempt + 1, **record["checks"][-1])
            if checked["passed"]:
                status(emit, f"第{attempt + 1}次Lean验证通过")
                break
            status(emit, f"第{attempt + 1}次Lean验证失败\n{checked['diagnostic']}")
            rejected = {item["tactic"] for item in record["checks"]}
            choices = {command: option for command, option in options.items() if command not in rejected}
            if not choices:
                raise RuntimeError("修正次数用尽，已保留完整诊断。")
            stage(emit, "repair", phase="started", attempt=attempt + 1, remaining_commands=list(choices))
            repair = client.ask(
                "You are the repair agent. Select one untried proof command using the real Lean "
                f"diagnostic. {spec.repair_hint}",
                {**context, "latest_diagnostic": checked["diagnostic"], "remaining_commands": list(choices)},
                object_schema(command={"type": "string", "enum": list(choices)}),
            )
            if repair.keys() != {"command"} or repair["command"] not in choices:
                raise ValueError("修正Agent返回了未登记或已被拒绝的证明命令。")
            candidate = choices[repair["command"]]
            stage(
                emit, "repair", phase="passed", attempt=attempt + 1, tactic=candidate.tactic,
                remaining_commands=list(choices),
            )
            status(emit, f"修正Agent给出 {candidate.tactic}")

        staged = work / spec.output_filename
        staged.write_text(proof_source(candidate, spec), encoding="utf-8")
        stage(emit, "recheck", phase="started")
        record["recheck"] = verify(staged, emit)
        stage(emit, "recheck", phase="passed" if record["recheck"]["passed"] else "failed", **record["recheck"])
        if not record["recheck"]["passed"]:
            raise RuntimeError("待导出文件重新编译失败。")
        record["final_tactic"] = candidate.tactic
        output = ROOT / "成果"
        output.mkdir(exist_ok=True)
        explanation = work / "证明说明.md"
        explanation_md = explain(record, candidate, spec)
        explanation.write_text(explanation_md, encoding="utf-8")
        save_json(log, record)
        for artifact in (staged, explanation, log):
            with tempfile.NamedTemporaryFile(dir=output, delete=False) as exported:
                temporary = Path(exported.name)
                try:
                    exported.write(artifact.read_bytes())
                    exported.close()
                    temporary.replace(output / artifact.name)
                finally:
                    temporary.unlink(missing_ok=True)
        stage(emit, "exported", files=[staged.name, explanation.name, log.name])
        status(emit, f"重新编译通过，成果已导出到{output}。")
        return {"record": record, "lean_code": proof_source(candidate, spec), "explanation_md": explanation_md}
    finally:
        save_json(log, record)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=MODEL, help="项目Ollama服务中的本地模型标签")
    parser.add_argument("--theorem", choices=THEOREMS, help=f"定理编号（默认{DEFAULT_THEOREM_ID}）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list-theorems", action="store_true", help="列出内置定理")
    mode.add_argument("--demo-failure", action="store_true", help="送检该定理的预设错误候选，演示Lean诊断与修正")
    mode.add_argument("--launch", action="store_true", help="启动可视化工作台，配合--cli运行原终端演示")
    mode.add_argument("--ui", action="store_true", help="启动本地可视化工作台")
    mode.add_argument("--check-export", action="store_true", help="再次编译成果中的Lean文件")
    mode.add_argument("--pull-model", action="store_true", help="将模型下载到项目内的Ollama模型目录")
    mode.add_argument("--import-gguf", type=Path, help="从已下载的GGUF文件导入本地模型")
    parser.add_argument("--pause", action="store_true", help="保留桌面启动窗口")
    parser.add_argument("--cli", action="store_true", help="使用终端，配合--launch运行故障注入演示")
    parser.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1"], help="工作台监听地址")
    parser.add_argument("--port", type=int, help="工作台端口，默认从8765开始，0表示系统分配")
    parser.add_argument("--no-browser", action="store_true", help="启动服务时跳过打开浏览器")
    args = parser.parse_args()
    if args.list_theorems:
        for spec in THEOREMS.values():
            print(f"{spec.id}\t{spec.name}\t{spec.output_filename}")
        return 0
    spec = get_theorem(args.theorem or DEFAULT_THEOREM_ID)
    if args.ui and args.cli:
        parser.error("--ui和--cli不能同时使用。")
    if args.port is not None and not 0 <= args.port <= 65535:
        parser.error("--port必须在0到65535之间。")
    try:
        if not args.cli and (args.ui or args.launch):
            from web_ui import serve

            LocalOllama(args.model)
            serve(args.host, args.port, args.model, open_browser=not args.no_browser)
            return 0
        temp_root = None if args.check_export else TOOLS
        with project_lock(), tempfile.TemporaryDirectory(prefix="run-", dir=temp_root) as run:
            work = Path(run)
            if not args.pull_model and args.import_gguf is None:
                prepare_lean(work)
            if args.check_export:
                output = ROOT / "成果"
                filename = spec.output_filename if args.theorem else exported_lean_filename(read_export_record(output))
                target = output / filename
                if not target.is_file() or target.is_symlink():
                    raise FileNotFoundError(f"成果中没有可复验的Lean文件：{filename}")
                result = verify(target)
                print(result["diagnostic"])
                return 0 if result["passed"] else 1
            if args.pull_model or args.import_gguf is not None:
                return manage_model(args)
            run_model(args.model, work, args.demo_failure or args.launch, spec=spec)
            return 0
    except subprocess.CalledProcessError as exc:
        print(f"导入模型失败：{exc.stdout}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"运行失败：{exc}", file=sys.stderr)
        return 1
    finally:
        if args.pause:
            try:
                input("\n按Enter键关闭窗口。")
            except (EOFError, KeyboardInterrupt):
                pass


def manage_model(args: argparse.Namespace) -> int:
    client = LocalOllama(args.model)
    with ollama_server(client):
        if args.import_gguf is not None:
            import_model(args.import_gguf, args.model)
            print(f"GGUF模型已导入：{args.model}")
        else:
            result = client.request("/api/pull", {"model": args.model, "stream": False}, timeout=900)
            if result.get("status") != "success":
                raise RuntimeError(f"模型下载未完成：{result}")
            print(f"模型已下载：{args.model}")
    return 0


def run_model(
    model: str, work: Path, inject_fault: bool, emit: Emitter = None, spec: TheoremSpec = DEFAULT_THEOREM,
) -> dict:
    client = LocalOllama(model)
    failed_log = TOOLS / "last-failure.json"
    try:
        with ollama_server(client) as version:
            stage(emit, "ollama_ready", version=version)
            models = {entry["name"]: entry["digest"] for entry in client.request("/api/tags")["models"]}
            if model not in models:
                raise RuntimeError(f"项目缺少模型{model}，请先运行python3 prove.py --pull-model。")
            result = prove(client, version, models[model], work, inject_fault, emit, spec)
    except Exception:
        record = work / "运行记录.json"
        if record.is_file():
            shutil.copyfile(record, failed_log)
            if emit is None:
                print(f"失败记录：{failed_log}", file=sys.stderr)
            else:
                event(emit, "log", message=f"失败记录：{failed_log}")
        raise
    failed_log.unlink(missing_ok=True)
    return result


def run_workbench_proof(
    model: str, inject_fault: bool, emit: Callable[[dict], None], spec: TheoremSpec = DEFAULT_THEOREM,
) -> None:
    event(
        emit, "run_started", mode="demo-failure" if inject_fault else "standard",
        model=model, fault_requested=inject_fault, theorem_id=spec.id, timestamp=datetime.now(timezone.utc).isoformat(),
    )
    partial = None
    try:
        with project_lock(), tempfile.TemporaryDirectory(prefix="run-", dir=TOOLS) as run:
            work = Path(run)
            try:
                prepare_lean(work, emit)
                result = run_model(model, work, inject_fault, emit, spec)
            except Exception:
                try:
                    partial = json.loads((work / "运行记录.json").read_text(encoding="utf-8"))
                except (ValueError, OSError):
                    pass
                raise
    except Exception as exc:
        event(emit, "run_failed", error=str(exc), record=partial)
    else:
        event(emit, "run_completed", **result)


if __name__ == "__main__":
    raise SystemExit(main())
