"""只读课程样例。预期值独立于审查程序，下载只读取清单内的文件。"""

from io import BytesIO
from pathlib import Path
from typing import NamedTuple
from zipfile import ZIP_DEFLATED, ZipFile

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.views.decorators.http import require_safe

ROOT = Path(__file__).parent / "samples" / "library"


class Sample(NamedTuple):
    filename: str
    count: int | None
    check: str

    @property
    def code(self):
        return self.filename.split("_", 1)[0]

    @property
    def expected(self):
        return "应拒收" if self.count is None else f"{self.count} 条候选"


GROUPS = {
    "连续修订": [
        Sample(
            "A01_图书预约_v1.md",
            5,
            "缺少质量要求、尽快、R-02 缺验收，以及学生与读者、教师与老师两组混用。",
        ),
        Sample(
            "A02_图书预约_v2.md", 2, "仍缺 R-02 验收条件，教师与老师仍混用。回到旧版核对其余三项。"
        ),
        Sample(
            "A03_图书预约_v3.md",
            0,
            "已补取消预约的验收条件并统一用词。教师需回到旧版逐项确认解决。",
        ),
    ],
    "单项规则": [
        Sample("B01_空章节.md", 1, "第 18 行只有质量要求标题，TPL-06 内容待补充。"),
        Sample("B02_模糊表述.md", 4, "第 19、20 行分别出现及时、尽快、适当、友好。"),
        Sample("B03_相近编号.md", 1, "R-01 的验收为空。R-010 和 DR-R-01 的验收不能抵消它。"),
        Sample("B04_术语混用.md", 1, "第 7、10 行的学生和读者需要核对是否同义。"),
        Sample("B05_未编号需求.md", 1, "第 11 行的联系方式隐藏要求没有编号，需人工核对。"),
        Sample("B06_不适用声明.md", 1, "第 19 行声明不适用，但未给出理由。"),
    ],
    "人工复核与映射": [
        Sample(
            "C01_业务矛盾.md",
            0,
            "请人工对照第 4、7 节，第三条登记同时被要求拒绝和接受。本地规则无法识别这个冲突。",
        ),
        Sample("C02_有效映射.md", 0, "第 6 节标题不同，但 TPL-06 显式指向有正文的第 6 节。"),
        Sample("C03_无效映射.md", 1, "第 26 行的 TPL-06 指向不存在的第 9 节。"),
    ],
    "格式与证据定位": [
        Sample("D01_器材借还.docx", 2, "及时位于第 1 表第 2 行第 2 列，友好位于第 12 段。"),
        Sample("D02_自习室预约.pdf", 1, "第 1 页第 12 行含尽快。第 2 页有 R-02 验收依据。"),
        Sample(
            "D03_自习室预约混合版.pdf",
            6,
            "第 2 页是图片，须提示未审。对照 D02，另有四项模板缺失及 R-02 缺验收。",
        ),
        Sample("D04_GB18030.txt", 1, "以 GB18030 解码，第 19 行含及时。"),
        Sample("D05_UTF8带BOM.txt", 1, "第 19 行已给出不适用理由，仍需人工核对。"),
    ],
    "上传拒收": [
        Sample("E01_含空字节.txt", None, "纯文本不能包含空字节"),
        Sample("E02_编码无效.txt", None, "无法解码文本"),
        Sample("E03_纯图片.pdf", None, "PDF 没有可提取文字"),
        Sample("E04_纯空白.txt", None, "文件没有可读正文"),
    ],
}
SAMPLES = {item.code: item for group in GROUPS.values() for item in group}


def archive():
    data = BytesIO()
    guide = [
        "# 审查测试文档库",
        "全部为虚构数据。解压后每次上传一份文件。请使用测试组，首次有效提交会锁组。",
        "在同一小组依次提交 A01、A02、A03。先在 A01 确认问题，再对照新版逐项解决。",
        "下列数量仅指本地规则候选，包含人工核对项。零候选不能证明文档正确。",
        "E 组应被拒收，不增加版本、不触发审查、不改变锁组状态。",
    ]
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as bundle:
        for title, items in GROUPS.items():
            guide.append(f"## {title}")
            for item in items:
                bundle.write(ROOT / item.filename, item.filename)
                guide.append(f"- [{item.filename}]({item.filename})　{item.expected}。{item.check}")
        bundle.writestr("使用说明与预期结果.md", "\n\n".join(guide) + "\n")
    data.seek(0)
    return data


@login_required
@require_safe
def index(request):
    return render(request, "submissions/library.html", {"groups": GROUPS, "total": len(SAMPLES)})


@login_required
@require_safe
def download(request, code):
    if code == "all":
        return FileResponse(archive(), as_attachment=True, filename="审查测试文档库.zip")
    sample = SAMPLES.get(code)
    if not sample:
        raise Http404
    return FileResponse(
        (ROOT / sample.filename).open("rb"),
        as_attachment=True,
        filename=sample.filename,
        content_type="application/octet-stream",
    )
