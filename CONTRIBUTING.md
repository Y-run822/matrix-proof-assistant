# 贡献指南

## 本地开发

克隆仓库后在项目根目录运行以下检查。单元测试只使用Python 3.9+标准库和本机回环HTTP服务。JavaScript语法检查需要Node.js。

```sh
python3 -m py_compile theorems.py prove.py web_ui.py tests/test_prover.py
python3 -m unittest discover -s tests -v
node --check ui/app.js
sh -n "启动矩阵论证明助手.app/Contents/Resources/start.command"
```

如需运行完整证明，按[快速开始](README.md#快速开始)准备Lean和Ollama，再运行 `python3 prove.py --ui`。动手修改前可运行 `python3 prove.py --check-export` 验证示例成果。

## 扩展矩阵定理

1. 在`theorems.py`的`THEOREMS`中添加一个`TheoremSpec`。填写唯一的定理ID、Lean定理名和导出文件名，写出带独立维度的Lean命题、网页公式与无障碍描述、矩阵维度和逐元素证明。导入使用`MATRIX_IMPORT`，即`import Mathlib.Data.Matrix.Mul`。
2. 在仅含该导入的临时Lean文件中使用`#check`确认引理签名。登记引理和允许的实参顺序，并从中选出一个正确候选和一个会触发Lean类型错误的故障候选。写明诊断原因和修正提示。
3. 使用`proof_source(candidate, spec)`在临时目录分别生成两个候选。用`lake env lean`编译，确认正确候选通过公理白名单，故障候选返回非零退出码和类型诊断。保留`成果/`中的示例可供复验。
4. 运行`python3 prove.py --list-theorems`和单元测试，在浏览器中确认定理选择、运行轨迹和文件标签。CLI、API和界面都从题库读取定理。同步更新README中的题库表和题库覆盖测试。

提交PR时请说明改动和验证结果。工具链、模型和缓存保存在本地的 `.tools/` 与 `.lake/`。
