# MinerU PDF Batch Parser

基于 [MinerU](https://mineru.net) API 的 PDF 批量解析工具，将 PDF 论文转换为 Markdown + 图片。

## 功能

- 批量解析 PDF，输出 Markdown 全文 + 提取的图片
- 支持增量处理（自动跳过已解析的文件）
- 为每个 PDF 创建独立目录，保留原文件名
- 自动创建指向原始 PDF 的软链接

## 输出结构

```
parsed_paper/
├── paper_a/
│   ├── full.md          # 解析后的 Markdown
│   ├── images/          # 从 PDF 提取的图片
│   └── paper_a.pdf      # 指向原始 PDF 的软链接
├── paper_b/
│   ├── full.md
│   ├── images/
│   └── paper_b.pdf
└── ...
```

## 快速开始

### 1. 安装依赖

```bash
pip install requests
```

### 2. 配置 API Token

复制 `.env.example` 为 `.env`，填入你的 MinerU API Token：

```bash
cp .env.example .env
```

```env
MINERU_TOKEN=your_token_here
```

Token 获取方式：注册 [mineru.net](https://mineru.net) 账号后在个人设置中获取。

也可以通过环境变量设置：

```bash
export MINERU_TOKEN="your_token_here"
```

### 3. 运行

```bash
# 解析目录下所有 PDF
python batch_parse.py /path/to/pdf/directory

# 指定输出目录
python batch_parse.py /path/to/pdf/directory -o /path/to/output

# 强制重新解析（忽略已解析的文件）
python batch_parse.py /path/to/pdf/directory --force
```

## 命令行参数

| 参数 | 说明 |
|------|------|
| `pdf_dir` | 包含 PDF 文件的目录（必填） |
| `-o, --output` | 输出目录（默认：`<pdf_dir>/parsed_paper`） |
| `--force` | 强制重新解析所有文件 |

## 注意事项

- 解析速度取决于 PDF 页数和 MinerU 服务端负载，通常单个文件需要 15s ~ 4min
- API Token 不会上传到 GitHub（已通过 `.gitignore` 排除 `.env` 文件）
- 如需上传解析结果到自己的仓库，可手动 `git add` 后 push
