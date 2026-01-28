import sqlite3
import pandas as pd

def add_users_to_df(df, users):
    user_info_columns = pd.DataFrame(users)
    
    results_df = df.merge(
        user_info_columns,
        on='canonical_developer_id',
        how='left'
    )
    return results_df

def get_users_from_db(db_filepath, developer_ids):
    conn = sqlite3.connect(db_filepath)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    placeholders = ','.join('?' * len(developer_ids))

    cur.execute(f"""
        SELECT * FROM user_info
        WHERE canonical_developer_id IN ({placeholders})
    """, developer_ids)

    rows = [dict(row) for row in cur.fetchall()]

    conn.close()

    return rows