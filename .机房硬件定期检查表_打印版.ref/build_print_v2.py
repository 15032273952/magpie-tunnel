# -*- coding: utf-8 -*-
"""A4 纵向打印版检查单：周期改为「每（　）天检查一次」自填；无处置流程；时间全空。"""
try:
    import openpyxl
except ImportError:
    import subprocess, sys
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "openpyxl>=3.1.0"])
    import openpyxl

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import CellIsRule
from openpyxl.worksheet.page import PageMargins
from openpyxl.utils import get_column_letter

OUTPUT = "/Users/zhouchangming/Downloads/python/机房硬件定期检查表_打印版.xlsx"
TITLE = "机房硬件定期检查表（A4 纵向打印版）"


def xl_color(css_hex: str) -> str:
    value = css_hex.removeprefix("#").upper()
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB, got: {css_hex}")
    return "FF" + value


XL_BLACK = xl_color("#000000")
XL_WHITE = xl_color("#FFFFFF")
XL_HEAD_BG = xl_color("#F2F2F2")
XL_LABEL_BG = xl_color("#F7F7F7")
XL_BORDER = xl_color("#595959")
XL_LIGHT_BORDER = xl_color("#BFBFBF")
XL_RED_BG = xl_color("#FFC7CE")
XL_RED_TX = xl_color("#9C0006")
XL_MUTED = xl_color("#595959")

medium = Side(style="medium", color=XL_BORDER)
thin = Side(style="thin", color=XL_LIGHT_BORDER)
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
HEAD_BOX = Border(left=thin, right=thin, top=medium, bottom=medium)

F_TITLE = Font(size=15, bold=True, color=XL_BLACK)
F_SUB = Font(size=10, color=XL_MUTED)
F_LINE = Font(size=10.5, color=XL_BLACK)
F_NOTE = Font(size=9, color=XL_MUTED)
F_HEAD = Font(size=10, bold=True, color=XL_BLACK)
F_BODY = Font(size=10, color=XL_BLACK)

FILL_HEAD = PatternFill("solid", fgColor=XL_HEAD_BG)
FILL_LABEL = PatternFill("solid", fgColor=XL_LABEL_BG)
FILL_RED = PatternFill("solid", fgColor=XL_RED_BG)

A_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=False)
A_WRAP = Alignment(horizontal="left", vertical="center", wrap_text=True)
A_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

# 锚点：1 标题 / 2 副标题 / 3-7 手写抬头 / 8 空 / 9 口径 / 10 表头
#        / 11-22 明细 / 23 备注 / 24 归档
HEADER_ROW = 10
DATA_START, DATA_END = 11, 22
NOTE_ROW, FOOT_ROW = 23, 24


def put(ws, addr, value=None, font=F_BODY, fill=None, align=A_LEFT, border=BOX):
    c = ws[addr]
    if value is not None:
        c.value = value
    c.font = font
    c.alignment = align
    c.border = border
    if fill is not None:
        c.fill = fill
    return c


def merge_line(ws, row, text, font=F_LINE, fill=None, height=26, border=BOX, align=A_LEFT):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
    for col in range(1, 9):
        c = ws.cell(row=row, column=col)
        c.border = border
        if fill is not None:
            c.fill = fill
    put(ws, f"A{row}", text, font, fill, align, border)
    ws.row_dimensions[row].height = height


wb = Workbook()
wb.properties.title = TITLE
wb.properties.subject = "大学计算机机房硬件定期检查单（A4 纵向可打印）"
wb.properties.creator = "信息服务中心"
ws = wb.active
ws.title = "检查单"

widths = {"A": 6, "B": 26, "C": 9, "D": 9, "E": 8, "F": 13, "G": 28, "H": 12}
for col, w in widths.items():
    ws.column_dimensions[col].width = w

merge_line(ws, 1, "计算机机房硬件定期检查单", F_TITLE, None, 34,
           Border(bottom=medium), A_CENTER)
merge_line(ws, 2,
           "信息服务中心　|　一个机房一张单　|　主检人与复核人须同时到场、分别签字",
           F_SUB, None, 20, Border(bottom=thin), A_CENTER)

merge_line(ws, 3,
           "检查单号：__________　　机房编号：__________　　检查类型：□ 常规　□ 抽查　□ 专项")
merge_line(ws, 4,
           "计划检查时间：__________　　实际检查时间：__________")
merge_line(ws, 5,
           "上次检查时间：__________　　检查周期：每（　　　）天检查一次")
merge_line(ws, 6,
           "主检人（责任人 A）：__________　　复核人（责任人 B）：__________")
merge_line(ws, 7,
           "主检签字：__________　　复核签字：__________　　本次异常项数：______")
ws.row_dimensions[8].height = 6
merge_line(ws, 9,
           "填写口径：检查周期括号内自行填写间隔天数（如 30 或 60）；台账 / 实盘按件数填，差异＝实盘－台账；异常情况写明机位号、资产编号与照片编号；状态类检查项在 G 栏文字说明。",
           F_NOTE, None, 30, Border(bottom=thin), A_WRAP)

headers = ["序号", "检查内容", "台账", "实盘", "差异",
           "结果\n□正常 □异常", "异常情况记录\n（机位号 / 资产编号 / 照片编号）", "异常类型"]
for i, h in enumerate(headers, start=1):
    put(ws, f"{get_column_letter(i)}{HEADER_ROW}", h, F_HEAD, FILL_HEAD, A_CENTER, HEAD_BOX)
ws.row_dimensions[HEADER_ROW].height = 38

items = [
    "主机整机数量、机箱锁具",
    "防拆封签、资产标签完好数",
    "资产编号 / 序列号逐台核对",
    "硬盘 / SSD 数量与序列号",
    "内存条型号、容量、条数",
    "CPU / 显卡（抽查开箱）",
    "显示器数量与资产标签",
    "键盘数量",
    "鼠标数量",
    "网线、电源适配器等附件",
    "交换机 / 机柜 / 投影设备",
    "门窗、门禁、监控、钥匙",
]
for idx, text in enumerate(items):
    r = DATA_START + idx
    ws.row_dimensions[r].height = 30
    put(ws, f"A{r}", idx + 1, F_BODY, None, A_CENTER)
    put(ws, f"B{r}", text, F_BODY, None, A_WRAP)
    for col in "CDEFGH":
        put(ws, f"{col}{r}", None, F_BODY, None, A_WRAP)
    for col in "CDE":
        ws[f"{col}{r}"].number_format = "0"

dv_result = DataValidation(type="list", formula1='"正常,异常"', allow_blank=True)
ws.add_data_validation(dv_result)
dv_result.add(f"F{DATA_START}:F{DATA_END}")
dv_type = DataValidation(type="list",
                         formula1='"缺失,数量不符,序列号不符,封签破损,外观损坏,无法开机,其他"',
                         allow_blank=True)
ws.add_data_validation(dv_type)
dv_type.add(f"H{DATA_START}:H{DATA_END}")

ws.conditional_formatting.add(
    f"F{DATA_START}:F{DATA_END}",
    CellIsRule(operator="equal", formula=['"异常"'], fill=FILL_RED,
               font=Font(size=10, bold=True, color=XL_RED_TX)))
ws.conditional_formatting.add(
    f"E{DATA_START}:E{DATA_END}",
    CellIsRule(operator="lessThan", formula=["0"],
               font=Font(size=10, bold=True, color=XL_RED_TX)))

ws.merge_cells(start_row=NOTE_ROW, start_column=1, end_row=NOTE_ROW, end_column=2)
put(ws, f"A{NOTE_ROW}", "备注（手写补充说明）", F_BODY, FILL_LABEL, A_CENTER)
ws[f"B{NOTE_ROW}"].border = BOX
ws[f"B{NOTE_ROW}"].fill = FILL_LABEL
ws.merge_cells(start_row=NOTE_ROW, start_column=3, end_row=NOTE_ROW, end_column=8)
put(ws, f"C{NOTE_ROW}", None, F_BODY, None, A_LEFT)
for col in "DEFGH":
    ws[f"{col}{NOTE_ROW}"].border = BOX
ws.row_dimensions[NOTE_ROW].height = 30
merge_line(ws, FOOT_ROW,
           "本单一式两份：机房留存一份、信息服务中心归档一份。",
           F_NOTE, None, 20, Border(top=medium), A_CENTER)

ws.page_setup.orientation = "portrait"
ws.page_setup.paperSize = ws.PAPERSIZE_A4
ws.page_setup.fitToWidth = 1
ws.page_setup.fitToHeight = 1
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.print_options.horizontalCentered = True
ws.print_area = f"A1:H{FOOT_ROW}"
ws.page_margins = PageMargins(left=0.3, right=0.3, top=0.35, bottom=0.35,
                              header=0.15, footer=0.2)
ws.oddFooter.left.text = "信息服务中心 · 机房硬件检查"
ws.oddFooter.center.text = "第 &P 页 / 共 &N 页"
ws.sheet_view.showGridLines = False

wb.save(OUTPUT)
print("saved:", OUTPUT, "| orientation:", ws.page_setup.orientation,
      "| print_area:", ws.print_area)
