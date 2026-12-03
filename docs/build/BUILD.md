# Build the user manuals / 构建用户手册

On Windows, run `docs\build\build_manual.bat` to create the two PDFs and
keep the merged Markdown files in the directory above the repository.
Use `--merge-only` to generate only the merged Markdown.

在 Windows 上运行 `docs\build\build_manual.bat`，在仓库上一级生成中英文 PDF，
并保留合并后的 Markdown。只需合并文档时，加 `--merge-only`。

To build only PDFs, as the release workflow does, run this from the repository root.
仅构建 PDF 时，在仓库根目录运行与发布流程相同的命令。

```sh
python docs/build/build_manual.py --pdf-dir release
```

The filenames use the cover date and language, for example
`AnnotationReviewer_UserDocumentation_20261124_en.pdf` and
`AnnotationReviewer_UserDocumentation_20261124_zh.md`.
Same-name Markdown and PDF files are replaced after the new files are written.
PDF intermediates are created under the PDF output directory and cleaned up after the build.
Use `--md-dir` to keep both merged Markdown files there or in a different directory.
Use `--docs` and `--output` to merge a single language.

文件名包含封面日期和语言代码。新文件写完后替换同名 Markdown 和 PDF。
PDF 中间文件暂存在 PDF 输出目录下，构建结束后清理。
可以用 `--md-dir` 指定合并稿的保留目录，也可以用 `--docs` 和 `--output` 单独合并一种语言。

PDF builds require Python 3.10+, Pandoc, PowerShell, and XeLaTeX or Tectonic.
On Windows, the builder can use a [portable Tectonic](https://github.com/tectonic-typesetting/tectonic/releases)
extracted as `docs/build/.tools/tectonic.exe` when no TeX compiler is on PATH.
Use `--engine` to select a compiler by path. On Linux, install the TeX Live Chinese,
LaTeX extra, and recommended font packages. The templates load TeX Gyre Termes and
Heros, Noto Serif SC and Sans SC, JetBrains Mono, and DejaVu Sans from `fonts/`.
Use the same compiler and Pandoc versions to compare pagination across machines.

PDF 构建依赖 Python 3.10+、Pandoc、PowerShell 和 XeLaTeX 或 Tectonic。
Windows 的 PATH 中找不到 TeX 编译器时，可以把
[便携版 Tectonic](https://github.com/tectonic-typesetting/tectonic/releases) 解压为
`docs/build/.tools/tectonic.exe`。也可用 `--engine` 指定编译器路径。
Linux 还需安装 TeX Live 中文、LaTeX extra 和推荐字体包。
本地和云端模板都从 `fonts/` 加载同一套字体。对比分页时也应使用相同版本的编译器和 Pandoc。

Edit the numbered Markdown chapters in `docs/en` and `docs/zh`.
正文请编辑 `docs/en` 和 `docs/zh` 中的编号分章。
