# edel-02-fossil

[English](README.md) · [格式规范](docs/spec-v0.1.md) · [实测报告](docs/verification-v0.1.md)

Edel Lab 02 号实验。把文字或小型档案编译成自带解码说明的 `.fossil`，也可导出带完整说明的黑白 SVG。即使原软件失传，读者仍可根据幸存的 ASCII 说明和标准 SHA-256 算法重建原始字节。

![数字石碑 10 秒实机演示：破坏、跨世纪还原与超限拒收](docs/demo.gif)

## 快速启动

安装 Python 3.9 或更新版本（macOS / Linux / Windows 均可）后，在项目目录运行一条命令，macOS 也可在 Finder 中双击 `start.command`。

```sh
./start.command
```

首次运行会按需创建 `.venv`。程序只监听本机回环地址，自动选端口并打开浏览器。仅显示网址可用 `./start.command --no-browser`。按 Ctrl+C 停止。运行时只用 Python 标准库和原生 HTML、CSS、JavaScript，无需联网、密钥、数据库或前端构建。

## 十秒实验

1. 选择「百年信笺」，点击「擦除 20% 连续角落」。还可以直接拖动涂黑或叠加「模拟 50 年比特腐烂」。
2. 点击「执行跨世纪还原」，核对原文、受损编码字节、还原结果与两行 SHA-256。
3. 点击「超限拒收演示」，观察 60% 连片擦除触发拒收。失败列表给出受影响的码字和原文字节范围。

「50 年」是实验情境，每次每个码字最多随机翻转 16 个字节中的一位。它不能预测实际介质寿命。

**保存时请留意当前状态。**「导出 .fossil」保留现有损毁与擦除位图。保存初始版本请先重置。「打印 SVG」通过完整校验后输出修复版，纸面包含译码说明。读回纸张时仍需人工或外部工具定位网格。网页关闭后不会自动保存。

## 文件命令

可封存任意原始字节，单份上限 71,928 字节。需保留原始换行和文件编码时直接导入文件。命令行拒绝覆盖已有输出。

```sh
.venv/bin/python -m edel_fossil encode README_zh.md archive.fossil
.venv/bin/python -m edel_fossil inspect archive.fossil
.venv/bin/python -m edel_fossil decode archive.fossil restored.md
.venv/bin/python -m edel_fossil svg archive.fossil sheet.svg
python3 -I -S reference_decoder.py archive.fossil independent.md
cmp README_zh.md independent.md
```

`inspect` 只读头部。最后两条命令用独立解码器复原并进行逐字节比较。`reference_decoder.py` 只需一个文件和标准库，按说明头中的 Berlekamp–Welch 方程求解。

## 纠错保证

RS(255,127) 对**每个码字**的保证为 **2 × 未知错误字节数 + 已知擦除字节数 ≤ 128**。交织可分散连续损毁。局部极度集中的损毁即使总占比很低也会超限。字节偏移必须可定位，至少一份头和必要的擦除位图必须可验证。

还原会检查分块标签、零填充、精确长度和全局 SHA-256。失败时不返回任何原文字节。摘要不能认证来源或抵挡整份伪造。长期保存请留存多份独立介质，并另存可信摘要。

## 复验

创建 `.venv`（运行一次 `./start.command` 或 `python3 -m venv .venv`）后，安装测试依赖并运行：

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.verify
```

`scripts.verify` 仅使用标准库。项目源码采用 [MIT 许可](LICENSE)。
