"""
多格式数据导出模块：支持 CSV, Excel(含 .xls), SQLite, JSON 及全部导出
"""

import json
import logging
import os
import sqlite3

import numpy as np
import pandas as pd

from .paths import resolve_output_path

logger = logging.getLogger(__name__)

# 表格首列序号
INDEX_COLUMN = "序号"

# 输出文件后缀 -> 导出格式（auto 模式的推断依据，全模块统一使用这一份）
EXT_FORMAT_MAP = {
    ".csv": "csv",
    ".xlsx": "excel",
    ".xls": "excel",
    ".db": "sqlite",
    ".sqlite": "sqlite",
    ".json": "json",
}

VALID_FORMATS = frozenset({"auto", "csv", "excel", "sqlite", "json", "all"})


class DataExporter:
    """负责把采集到的记录落盘为各种格式。"""

    @staticmethod
    def export(
        records: list[dict],
        output_path: str,
        format_type: str = "auto",
        table_name: str = "ctrip_comments",
        overwrite: bool = False,
    ) -> list[str]:
        """
        导出数据为指定格式

        :param records: 爬取到的字典列表
        :param output_path: 输出文件或基础路径
        :param format_type: auto | csv | excel | sqlite | json | all
        :param table_name: SQLite 表名
        :param overwrite: SQLite 导出时是否覆盖已有表。
                          False（默认）会按内容去重后追加，避免重复运行产生重复行。
        :return: 成功导出的文件绝对路径列表
        """
        format_lower = format_type.lower()
        if format_lower not in VALID_FORMATS:
            raise ValueError(
                f"Unsupported export format: {format_type!r}. "
                f"Expected one of: {', '.join(sorted(VALID_FORMATS))}."
            )

        if not records:
            logger.warning("No data to export.")
            return []

        df = pd.DataFrame(records)
        # 确保存在序号列
        if INDEX_COLUMN not in df.columns:
            df.insert(0, INDEX_COLUMN, range(1, len(df) + 1))

        output_path = str(resolve_output_path(output_path))
        base_dir = os.path.dirname(output_path)
        if base_dir:
            os.makedirs(base_dir, exist_ok=True)

        base_name, ext = os.path.splitext(output_path)
        ext = ext.lower()

        # 自动推断格式（非 all 的各格式统一写到 base_name + 对应后缀）
        if format_lower == "auto":
            format_lower = EXT_FORMAT_MAP.get(ext, "csv")

        exported_files: list[str] = []

        # 1. CSV
        if format_lower in ("csv", "all"):
            csv_path = base_name + ".csv"
            df.to_csv(csv_path, index=False, encoding="utf-8-sig")
            exported_files.append(csv_path)

        # 2. Excel（.xlsx 用 openpyxl；.xls 由 xlwt 直写，pandas 3 已移除该引擎）
        if format_lower in ("excel", "all"):
            suffix = (
                ".xlsx" if format_lower == "all" else (ext if ext in (".xlsx", ".xls") else ".xlsx")
            )
            excel_path = base_name + suffix
            DataExporter._write_excel(df, excel_path)
            exported_files.append(excel_path)

        # 3. SQLite
        if format_lower in ("sqlite", "all"):
            sqlite_path = base_name + ".db"
            DataExporter._write_sqlite(df, sqlite_path, table_name, overwrite=overwrite)
            exported_files.append(sqlite_path)

        # 4. JSON
        if format_lower in ("json", "all"):
            json_path = base_name + ".json"
            # 转为标准 utf-8 字典列表
            data_dict = df.to_dict(orient="records")
            with open(json_path, "w", encoding="utf-8") as f:
                # default 兜底 numpy 标量等非原生类型，避免 TypeError 中断导出
                json.dump(data_dict, f, ensure_ascii=False, indent=2, default=_json_default)
            exported_files.append(json_path)

        logger.info("Export complete. Saved %d review(s) to:", len(df))
        for path in exported_files:
            logger.info("    -> %s", path)

        return exported_files

    @staticmethod
    def _write_excel(df: pd.DataFrame, path: str) -> None:
        """写出 Excel 文件，按后缀选择引擎。"""
        ext = os.path.splitext(path)[1].lower()
        if ext == ".xls":
            DataExporter._write_legacy_xls(df, path)
        else:
            df.to_excel(path, index=False)

    @staticmethod
    def _write_legacy_xls(df: pd.DataFrame, path: str) -> None:
        """
        使用 xlwt 直接写出 .xls（BIFF8）文件。

        pandas 3.x 已移除 xlwt 写入引擎，而 xlrd >= 2.0 也已不再支持写 .xls，
        因此这里手写一份最小可用的 xlwt 导出实现。
        """
        try:
            import xlwt
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的兜底提示
            raise RuntimeError("导出 .xls 需要 xlwt，请先执行: uv pip install xlwt") from exc

        workbook = xlwt.Workbook(encoding="utf-8")
        sheet = workbook.add_sheet("Sheet1")

        # 表头
        for col_idx, column in enumerate(df.columns):
            sheet.write(0, col_idx, str(column))

        # 数据行
        for row_idx, row in enumerate(df.itertuples(index=False, name=None), start=1):
            for col_idx, value in enumerate(row):
                if pd.isna(value):
                    continue
                if isinstance(value, (bool, np.bool_)):
                    sheet.write(row_idx, col_idx, "TRUE" if value else "FALSE")
                elif isinstance(value, (int, float, np.integer, np.floating)):
                    sheet.write(row_idx, col_idx, value.item() if hasattr(value, "item") else value)
                else:
                    # 控制 Excel 单元格最大长度 32767
                    text = str(value)
                    sheet.write(row_idx, col_idx, text[:32767])

        workbook.save(path)

    @staticmethod
    def _write_sqlite(
        df: pd.DataFrame,
        path: str,
        table_name: str,
        overwrite: bool = False,
    ) -> None:
        """
        写入 SQLite。

        默认（overwrite=False）时不会重复追加相同内容：若目标表已存在，
        先按内容列集合做差集过滤，只插入新增记录，避免重复运行产生重复行。
        """
        # sqlite3 的连接上下文管理器只负责提交/回滚事务，并不会关闭连接；
        # 这里额外用 try/finally 显式关闭，否则 .db 文件会一直被占用，
        # 在 Windows 上会导致后续无法覆盖导出到同一个路径。
        conn = sqlite3.connect(path)
        try:
            with conn:
                if overwrite:
                    df.to_sql(table_name, conn, if_exists="replace", index=False)
                    return

                existing = _read_table_columns(conn, table_name)
                if not existing:
                    df.to_sql(table_name, conn, if_exists="append", index=False)
                    return

                # 仅写入目标表与当前 DataFrame 共有的列，避免列不匹配导致写入失败
                common_cols = [c for c in df.columns if c in existing]
                if not common_cols:
                    df.to_sql(table_name, conn, if_exists="append", index=False)
                    return

                # 去重判定以非序号的内容列为准
                content_cols = [c for c in common_cols if c != INDEX_COLUMN] or common_cols
                content_indices = [common_cols.index(c) for c in content_cols]
                index_pos = common_cols.index(INDEX_COLUMN) if INDEX_COLUMN in common_cols else None

                quoted_cols = ", ".join(_quote_ident(c) for c in common_cols)
                quoted_table = _quote_ident(table_name)
                existing_rows = conn.execute(f"SELECT {quoted_cols} FROM {quoted_table}").fetchall()

                seen_keys: set[tuple] = set()
                max_existing_idx = 0
                for row in existing_rows:
                    seen_keys.add(_row_dedup_key([row[i] for i in content_indices]))
                    if index_pos is not None:
                        idx_val = row[index_pos]
                        if isinstance(idx_val, (int, float)) and not pd.isna(idx_val):
                            max_existing_idx = max(max_existing_idx, int(idx_val))

                keep_positions: list[int] = []
                to_insert_source = df[common_cols]
                for pos, row in enumerate(to_insert_source.itertuples(index=False, name=None)):
                    key = _row_dedup_key([row[i] for i in content_indices])
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    keep_positions.append(pos)

                if not keep_positions:
                    logger.info("Identical rows already exist in SQLite; nothing added (%s)", path)
                    return

                to_insert = to_insert_source.iloc[keep_positions].copy()
                # 重新对新增行顺序编号，保持序号递增连续
                if INDEX_COLUMN in to_insert.columns:
                    start_idx = max(max_existing_idx, len(existing_rows)) + 1
                    to_insert[INDEX_COLUMN] = range(start_idx, start_idx + len(to_insert))

                to_insert.to_sql(table_name, conn, if_exists="append", index=False)
                logger.info("Inserted %d new row(s) into SQLite (%s)", len(to_insert), path)
        finally:
            conn.close()


def _quote_ident(identifier: str) -> str:
    """安全转义 SQLite 标识符（表名/列名）。"""
    return '"' + identifier.replace('"', '""') + '"'


def _row_dedup_key(values: list[object]) -> tuple[object, ...]:
    """将一行内容列归一化为可哈希的去重键。"""
    key: list[object] = []
    for value in values:
        if pd.isna(value):
            key.append(None)
        elif isinstance(value, (bool, np.bool_)):
            key.append(bool(value))
        elif isinstance(value, (int, float, np.integer, np.floating)):
            key.append(value.item() if hasattr(value, "item") else value)
        else:
            key.append(str(value))
    return tuple(key)


def _read_table_columns(conn: sqlite3.Connection, table_name: str) -> list[str]:
    """读取已存在表的列名，表不存在时返回空列表。"""
    try:
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        )
        if cursor.fetchone() is None:
            return []
        cursor = conn.execute(f"PRAGMA table_info({_quote_ident(table_name)})")
        return [row[1] for row in cursor.fetchall()]
    except sqlite3.Error:
        return []


def _json_default(obj: object) -> object:
    """
    JSON 序列化的兜底转换。

    pandas 的 ``to_dict`` 会把整数列转成 numpy 标量（numpy.int64 等），
    这类对象默认无法被 ``json.dump`` 序列化。这里优先还原成原生 Python
    类型，实在无法还原的再退回字符串，保证导出不会中断。
    """
    item = getattr(obj, "item", None)
    if callable(item):
        try:
            return item()
        except Exception:
            pass
    return str(obj)
