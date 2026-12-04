import re
import pandas as pd


def normalize_section(value):
    """Course section as text: '01', '82', 'D1', ...

    Excel and pandas sometimes turn a section like '01' into the number 1
    (or 1.0), which then fails to match the text '01' when checking for
    duplicates. Strip spaces, drop a trailing '.0' and pad all-digit
    sections back to two digits. Missing values stay missing.
    """
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return value
    s = re.sub(r"\.0+$", "", str(value).strip())
    if s.isdigit():
        s = s.zfill(2)
    return s


def normalize_section_column(df, col="course_section"):
    """Normalize df[col] in place with normalize_section (if the column exists)."""
    if df is not None and col in df.columns:
        df[col] = df[col].map(normalize_section).astype(object)
    return df


def format_column_as_text(worksheet, df, col="course_section"):
    """Give an openpyxl worksheet column (written from df) the Text format '@'
    so Excel keeps entries like '01' as text when someone edits them."""
    if col not in df.columns:
        return
    from openpyxl.utils import get_column_letter
    letter = get_column_letter(list(df.columns).index(col) + 1)
    for cell in worksheet[letter]:
        cell.number_format = "@"

# ---- Status column -------------------------------------------------------
# Rows a scatter script adds are marked "New"; rows that were already in
# the faculty member's file are "acknowledged" (or keep whatever status
# they had). far_web_app shows an Acknowledge button for "New" rows.
STATUS_COL = "Status"
STATUS_NEW = "New"
STATUS_ACK = "acknowledged"


def mark_existing_status(df, col=STATUS_COL):
    """Give rows already in a faculty file a status: missing -> acknowledged."""
    if df is None:
        return df
    if col not in df.columns:
        df[col] = STATUS_ACK
    else:
        df[col] = df[col].astype(object).where(df[col].notna() & (df[col].astype(str).str.strip() != ""), STATUS_ACK)
    return df


def finish_status(df, col=STATUS_COL):
    """Rows with no status yet are new; put the status column last
    (make_cv's Excel drop-downs are tied to column letters, so new columns
    always go at the end)."""
    if col not in df.columns:
        df[col] = STATUS_NEW
    else:
        df[col] = df[col].astype(object).where(df[col].notna(), STATUS_NEW)
    cols = [c for c in df.columns if c != col] + [col]
    return df.loc[:, cols]


# This to allow people to modify the Sponsor or Title for better formatting etc...
def merge_keep_old_columns(df_new, df_old, cols_from_old=[]):
    # Join old columns onto new dataframe by index
    df_merged = df_new.join(df_old[list(cols_from_old)], how="left", rsuffix="_old")

    # Overwrite new columns with old values where available
    for col in cols_from_old:
        if f"{col}_old" in df_merged:
            df_merged[col] = df_merged[f"{col}_old"].combine_first(df_merged[col])
            df_merged.drop(columns=f"{col}_old", inplace=True)
    return df_merged


def _unique_keys(index):
    # Index values as strings, with an occurrence counter so repeated IDs stay distinct
    ids = pd.Series(pd.Index(index).astype(str))
    counts = ids.groupby(ids).cumcount()
    return [f"{i}#{n}" for i, n in zip(ids, counts)]


def update_keep_old(df_new, df_old, cols_from_old=()):
    """Update an existing indexed table with a new report.

    Rows in df_new replace matching rows in df_old (matched by index, compared as
    strings so numeric and text IDs line up), except that the columns listed in
    cols_from_old keep the value already in df_old (so user edits survive).
    Rows that are only in df_old are kept rather than dropped.
    """
    name = df_new.index.name or df_old.index.name
    new = df_new.copy()
    old = df_old.copy()
    new.index = _unique_keys(new.index)
    old.index = _unique_keys(old.index)
    cols = [c for c in cols_from_old if c in old.columns]
    merged = merge_keep_old_columns(new, old, cols)
    old_only = old.loc[~old.index.isin(merged.index)]
    if not old_only.empty:
        merged = pd.concat([merged, old_only])
    merged.index = pd.Index([k.rsplit("#", 1)[0] for k in merged.index], name=name)
    return merged
        

def merge_and_dedup(dfs, ignore_cols=None, keep="first", keep_only_first_cols=False, status_col=None):
    """
    Combine an iterable/list of DataFrames by stacking rows and drop duplicates.

    Parameters
    ----------
    dfs : iterable of pandas.DataFrame
        Iterable (list/tuple/generator) of DataFrames to combine.
    ignore_cols : list of str
        Columns to ignore when identifying duplicates
    keep : {"first", "last", False}
        Which duplicate to keep (passed to drop_duplicates)
    keep_only_first_cols : bool
        If True, only keep columns that appear in the first non-empty dataframe
        from `dfs` (preserves their order). This is useful when later frames
        add extra columns you don't want included in the combined result.
    status_col : str or None
        Name of a status column (e.g. "Status"). It is ignored when finding
        duplicates; each kept row takes the first non-missing status in its
        group of duplicates (so a row already in the file keeps its status
        even when the copy from the new report is the one kept), and rows
        with no status at all become "New". Mark the existing file's rows
        first with mark_existing_status.

    Returns
    -------
    pandas.DataFrame
    """
    if ignore_cols is None:
        ignore_cols = []
    # Filter out empty or all-NA DataFrames before concatenation to avoid
    # pandas FutureWarning about dtype inference changing in future versions.
    def _is_empty_or_all_na(df):
        if df is None:
            return True
        # No rows or no columns -> treat as empty
        if df.shape[0] == 0 or df.shape[1] == 0:
            return True
        # All values are NA
        try:
            return bool(df.isna().all().all())
        except Exception:
            return False

    # Build candidate frames from the provided iterable
    try:
        candidate_frames = list(dfs)
    except TypeError:
        raise TypeError("merge_and_dedup expects an iterable of DataFrames as 'dfs'")

    frames = [df for df in candidate_frames if not _is_empty_or_all_na(df)]

    if len(frames) == 0:
        # Return an empty DataFrame with the union of columns from inputs
        cols = pd.Index([])
        for cand in candidate_frames:
            if hasattr(cand, 'columns'):
                cols = cols.union(cand.columns)
        combined = pd.DataFrame(columns=cols)
    elif len(frames) == 1:
        combined = frames[0].copy().reset_index(drop=True)
    else:
        combined = pd.concat(frames, ignore_index=True)

    # Optionally restrict to columns present in the first (non-empty) frame
    if keep_only_first_cols and len(frames) >= 1:
        first_cols = list(frames[0].columns)
        if status_col and status_col in combined.columns and status_col not in first_cols:
            first_cols.append(status_col)
        cols_to_keep = [c for c in first_cols if c in combined.columns]
        combined = combined.loc[:, cols_to_keep].copy()

    # Columns to use for duplicate detection
    subset_cols = [c for c in combined.columns if c not in ignore_cols and c != status_col]

    if status_col and len(combined) > 0:
        if status_col not in combined.columns:
            combined[status_col] = pd.NA
        groups = combined.groupby(subset_cols, dropna=False, sort=False).ngroup()
        combined[status_col] = combined[status_col].astype(object).groupby(groups).transform("first")

    deduped = combined.drop_duplicates(subset=subset_cols, keep=keep)

    if status_col:
        deduped = finish_status(deduped.copy(), status_col)

    return deduped