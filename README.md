# 矩阵论证明助手

本地形式化证明工作台，内置六条经典矩阵定理。Ollama生成证明候选，Lean 4和mathlib验证候选并复验导出成果。

![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB) ![Lean 4.37.0](https://img.shields.io/badge/Lean-4.37.0-222222) ![Zero Dependencies](https://img.shields.io/badge/Zero%20Dependencies-Python%20%2F%20JS-16806A) [![MIT License](https://img.shields.io/badge/License-MIT-7954A1)](LICENSE)

## 功能

- 三个Agent协作。检索Agent读取真实的mathlib引理签名，证明Agent生成候选，修正Agent根据Lean编译器的原始诊断调整命令。
- Codex风格的本地Web工作台，通过SSE实时显示运行时间线，支持浅色和深色主题、故障注入演示与成果预览。
- 独立复验导出文件。Lean编译须成功，公理依赖必须在 `propext`、`Classical.choice`、`Quot.sound` 的白名单内。
- Python仅使用标准库，界面资源随仓库提供。工作台可在工具链和模型就绪后离线运行，无需CDN。

## 内置定理题库

| 定理ID | 定理 | Lean文件 |
| --- | --- | --- |
| `transpose_mul` | 矩阵乘积的转置公式（默认） | `TransposeProduct.lean` |
| `transpose_add` | 矩阵加法的转置公式 | `TransposeAdd.lean` |
| `transpose_transpose` | 矩阵二次转置对合律 | `TransposeTranspose.lean` |
| `mul_assoc` | 矩阵乘法结合律 | `MatrixMulAssoc.lean` |
| `mul_add` | 矩阵乘法左分配律 | `MatrixMulAdd.lean` |
| `add_mul` | 矩阵乘法右分配律 | `MatrixAddMul.lean` |

六条定理均只导入`Mathlib.Data.Matrix.Mul`。缓存就绪后，可离线编译正确候选、复现故障候选的类型诊断并检查公理依赖。

## 工作台预览

![浅色工作台，侧栏显示定理选择，主区域显示乘积转置的验证轨迹](docs/workbench-light.png)

![深色工作台，显示定理选择、验证轨迹和Lean成果](docs/workbench-dark.png)

## 架构

```mermaid
flowchart LR
    R["检索Agent · 查询引理签名"] --> P["证明Agent · 生成候选"]
    P --> L["Lean 4内核 · 检查候选"]
    L -->|编译诊断| F["修正Agent"]
    F -->|修正后的候选| L
    L -->|候选通过| V["独立复验 · 检查公理"]
    V -->|复验通过| E["导出Lean源码、证明说明和JSON"]
```

## 快速开始

安装[Python 3.9+](https://www.python.org/downloads/)、[Lean工具链管理器elan](https://lean-lang.org/install/)和[Ollama](https://ollama.com/download)。在克隆命令中填入GitHub仓库的实际地址。

```sh
git clone "https://github.com/Y-run822/matrix-proof-assistant.git" matrix-proof-assistant
cd matrix-proof-assistant
python3 prove.py --pull-model
python3 prove.py --ui
```

下载模型及首次准备Lean和mathlib时需要联网。打开工作台后，在「证明任务」中选择定理，再选择「标准直接证明」或「故障注入演示」，点击「开始形式化证明」。切换定理时主区域预览公式和维度，点击「任务记录」可查看对应的运行轨迹和成果。点击「复验导出成果」可用Lean重新检查最近一次成功导出的证明。工作台监听 `127.0.0.1`，默认从端口8765开始寻找可用端口。使用 `--no-browser` 可跳过自动打开浏览器。

## 离线包与双击启动

已有Apple芯片Mac离线包的用户可复制完整目录，保留隐藏的 `.tools/` 和 `.lake/`，其中含本机运行所需的工具、模型和缓存。GitHub克隆用户先完成[快速开始](#快速开始)并运行一次证明或复验以准备缓存。Windows、Linux和Intel Mac使用各平台安装的Lean和Ollama。

- **macOS** 双击 `启动矩阵论证明助手.app`。
- **Windows** 双击 `其他系统启动/启动助手.cmd`。
- **Linux** 给启动器添加执行权限（`chmod +x "其他系统启动/启动助手.desktop"`），按桌面环境的提示信任并打开。也可从终端运行 `python3 prove.py --ui`。

## CLI参考

| 选项 | 用途 |
| --- | --- |
| `--ui` | 启动本地Web工作台。 |
| `--cli` | 在终端运行证明。无参数时也使用终端。 |
| `--list-theorems` | 列出六条定理的ID、名称和Lean文件。 |
| `--theorem ID` | 选择终端证明或复验的定理，默认`transpose_mul`。 |
| `--demo-failure` | 送检该定理预设的错误候选，展示Lean诊断和修正过程。 |
| `--check-export` | 复验最近一次导出的Lean文件并打印公理依赖。可加`--theorem ID`指定文件。 |
| `--pull-model` | 下载所选模型到项目内的Ollama模型目录。 |
| `--import-gguf FILE` | 从本机GGUF文件导入模型。 |
| `--model NAME` | 指定本地Ollama模型标签，默认 `qwen2.5-coder:3b`。 |
| `--port PORT` | 指定Web端口，传入0由系统分配。 |

`python3 prove.py --theorem mul_assoc --demo-failure`可运行矩阵乘法结合律的故障演示。Lean源码按定理分别保存在`成果/`，证明说明和运行记录对应最近一次成功导出的证明。旧版运行记录缺少文件名时，复验默认使用`TransposeProduct.lean`。

## 仓库结构

```text
├── theorems.py                # 定理、候选引理、故障与证明说明
├── prove.py                   # 候选生成、Lean验证与导出
├── web_ui.py                  # 本地HTTP与SSE服务
├── ui/                        # HTML、CSS与JavaScript
├── docs/                      # 浅色与深色工作台截图
├── tests/test_prover.py        # 离线单元测试和本地HTTP测试
├── .github/workflows/ci.yml   # GitHub Actions
├── lean-toolchain             # Lean版本
├── lakefile.toml              # Lake项目配置
├── lake-manifest.json         # mathlib及其传递依赖
├── 成果/                      # Lean源码、证明说明和运行记录
├── 启动矩阵论证明助手.app/     # macOS启动器
└── 其他系统启动/               # Windows和Linux启动器
```

## 复现与版本锁定

- [lean-toolchain](lean-toolchain)锁定Lean 4.37.0，[lake-manifest.json](lake-manifest.json)记录mathlib及其传递依赖的提交。
- 示例离线模型为Qwen2.5-Coder-3B-Instruct Q4_K_M GGUF，SHA-256为 `724fb256bec1ff062b2f65e4569e871ad2e95ab2a3989723d1769c54294730b7`。如需复现该权重，下载固定修订版并校验哈希，再通过 `--import-gguf` 导入。模型使用其独立许可。[权重与哈希](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/blob/0176a16b23a3b49e84001eb37c99b0e5d5939492/qwen2.5-coder-3b-instruct-q4_k_m.gguf)
- 运行 `python3 prove.py --check-export` 可使用Lean验证已导出的证明，无需启动Ollama。

## 开发与测试

```sh
python3 -m unittest discover -s tests -v
```

单元测试无需安装Lean和Ollama。GitHub Actions在Python 3.9和3.12下运行测试，并检查Python、JavaScript和macOS启动脚本的语法。扩展定理和本地开发说明见[贡献指南](CONTRIBUTING.md)。

## 许可证

项目代码使用[MIT许可证](LICENSE)。
