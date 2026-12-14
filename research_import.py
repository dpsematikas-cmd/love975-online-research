from io import BytesIO
from zipfile import ZipFile
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

def inspect_workbook(raw, sheet=None, header=1, levels=1):
    if len(raw)>8*1024*1024:
        raise ValueError("File exceeds 8 MB")
    with ZipFile(BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist())>80*1024*1024 or len(z.infolist())>2000:
            raise ValueError("Workbook exceeds safety limits")
    wb=load_workbook(BytesIO(raw),read_only=True,data_only=True,keep_links=False)
    try:
        names=wb.sheetnames
        ws=wb[sheet] if sheet in names else wb[names[0]]
        if not 1<=header<=100 or levels not in (1,2,3):
            raise ValueError("Invalid header selection")
        if ws.max_column and ws.max_column>300:
            raise ValueError("Too many columns (maximum 300)")
        def clean(v):
            return "" if v is None else str(v)[:500]
        rows=list(ws.iter_rows(min_row=header,max_row=header+levels+9,max_col=min(ws.max_column or 300,300),values_only=True))
        headings=rows[:levels]
        columns=[]
        carry=[""]*max(0,levels-1)
        for i in range(len(rows[0])):
            parts=[]
            for j in range(levels):
                v=clean(headings[j][i])
                if j<levels-1:
                    if v: carry[j]=v
                    v=carry[j]
                if v: parts.append(v)
            leaf=clean(headings[-1][i]).strip().casefold()
            role={"artist":"artist","performer":"artist","καλλιτέχνης":"artist","title":"title","song name":"title","τραγούδι":"title","era":"year","year":"year","s.c":"genre","pos":"metric","positive":"metric","burn":"metric","to":"metric"}.get(leaf,"custom")
            columns.append(dict(index=i,letter=get_column_letter(i+1),label=" / ".join(parts) or get_column_letter(i+1),role=role))
        return dict(sheets=names,sheet=ws.title,header=header,levels=levels,columns=columns,preview=[[clean(v) for v in row] for row in rows[levels:]],max_row=ws.max_row)
    finally:
        wb.close()
