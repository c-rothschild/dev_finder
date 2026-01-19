import pandas as pd
import os

# CONFIGURATION - UPDATE THESE PATHS
# NOTE: Ensure you point these to your actual .parquet file locations
DATA_PATHS = {
    'ranks': '/Volumes/CHARLIE_SSD/open_data/eco_developer_contribution_ranks.parquet',
    'tenures': '/Volumes/CHARLIE_SSD/open_data/eco_developer_tenures.parquet',
    'identities': '/Volumes/CHARLIE_SSD/open_data/canonical_developers.parquet',
    'locations': '/Volumes/CHARLIE_SSD/open_data/canonical_developer_locations.parquet',
    'ecosystems': '/Volumes/CHARLIE_SSD/open_data/ecosystems.parquet'
}

# USER DEFINED PARAMETERS (The "Given Set")
# Adjust these values to filter your ideal candidate profile
TARGET_PARAMS = {
    'ecosystem': 'Ethereum',       # Example: 'ethereum', 'bitcoin', 'solana'
    'min_tenure_days': 365,        # Minimum days active
    'target_rank': 'full_time',    # Preference: 'Full-time', 'Part-time'
    'target_country': 'US'         # Optional: Two-letter country code
}

def get_ecosystem_id(filepath, ecosystem):
    columns = ['id', 'name']

    try:
        filters = [
            ('name', '==', ecosystem)
        ]
        df = pd.read_parquet(
            filepath,
            columns = columns,
            filters = filters,
            engine = 'pyarrow'
        )
        return df.iloc[0]['id']
    except Exception as e:
        print(f"error loading id for {ecosystem}: {e}")
        return ""


def load_filtered_ranks(filepath, ecosystem_id, target_rank):
    """
    Loads rank data efficiently by reading specific columns and filtering immediately.
    """
    print(f"Loading Ranks from {filepath}...")
    
    # NOTE: Check your file for exact column names. 
    # Assumed columns: 'developer_id', 'ecosystem', 'rank_tier'
    columns = ['canonical_developer_id', 'ecosystem_id', 'contribution_rank'] 
    
    try:
        # Predicate pushdown (filters applied *before* loading full data to RAM)
        # Requires pyarrow engine.
        filters = [
            ('ecosystem_id', '==', ecosystem_id),
            ('contribution_rank', '==', target_rank)
        ]
        
        df = pd.read_parquet(
            filepath, 
            columns=columns, 
            filters=filters,
            engine='pyarrow'
        )
        df = df.drop_duplicates(subset='canonical_developer_id', keep='first')
        return df
    except Exception as e:
        print(f"Error loading ranks: {e}")
        return pd.DataFrame()

def load_filtered_tenure(filepath, ecosystem_id, min_days):
    """
    Loads tenure data for the specific ecosystem.
    """
    print(f"Loading Tenures from {filepath}...")
    
    # NOTE: Check column names. Assumed: 'developer_id', 'ecosystem', 'tenure_days'
    columns = ['canonical_developer_id', 'ecosystem_id', 'tenure_days']
    
    try:
        filters = [('ecosystem_id', '==', ecosystem_id)]
        
        df = pd.read_parquet(
            filepath, 
            columns=columns, 
            filters=filters, 
            engine='pyarrow'
        )
        df = df.drop_duplicates(subset='canonical_developer_id', keep='first')
        
        # Further filter for minimum tenure
        return df[df['tenure_days'] >= min_days]
    except Exception as e:
        print(f"Error loading tenures: {e}")
        return pd.DataFrame()

def get_developer_identities(developer_ids, identities_path, locations_path, target_country=None):
    """
    Fetches emails and locations only for the filtered list of developers.
    """
    print("Hydrating developer identities....")
    # 1. Load Identities
    # Assumed columns: 'developer_id', 'email', 'github_id'
    cols_id = ['id', 'primary_developer_email_identity_id', 'primary_github_user_id']
    
    print('107')
    
    identities = pd.read_parquet(identities_path, columns=cols_id)

    
    # Filter to only the devs we care about
    matched_identities = identities[identities['id'].isin(developer_ids)]

    # Check if we have any matches
    if matched_identities.empty:
        print("Warning: No matching developer identities found.")
        return pd.DataFrame(columns=['canonical_developer_id', 'primary_developer_email_identity_id', 'primary_github_user_id'])
    

    matched_identities = matched_identities.rename(columns={'id': 'canonical_developer_id'})

    print('123')
    
    # 2. Load Locations (Optional)
    if target_country and locations_path:
        # Assumed columns: 'developer_id', 'country_code'
        cols_loc = ['canonical_developer_id', 'country']
        locations = pd.read_parquet(locations_path, columns=cols_loc)
        
        # Filter by country
        locations = locations[locations['country'] == target_country]
        # Check if we have any locations after filtering
        if locations.empty:
            print(f"Warning: No developers found in country '{target_country}'.")
            return pd.DataFrame(columns=['canonical_developer_id', 'primary_developer_email_identity_id', 'primary_github_user_id'])
        
        
        # Inner join to keep only developers in the target location
        matched_identities = matched_identities.merge(
            locations, 
            on='canonical_developer_id', 
            how='inner'
        )
    
    return matched_identities

def main():
    ecosystem_id = get_ecosystem_id(
        DATA_PATHS['ecosystems'],
        TARGET_PARAMS['ecosystem']
    )
    print(f"ecosystem id: {ecosystem_id}")
    # 1. Filter by Ranks (The largest reduction step)
    ranks_df = load_filtered_ranks(
        DATA_PATHS['ranks'], 
        ecosystem_id, 
        TARGET_PARAMS['target_rank']
    )
    
    if ranks_df.empty:
        print("No developers found matching rank criteria.")
        return

    # 2. Filter by Tenure
    tenure_df = load_filtered_tenure(
        DATA_PATHS['tenures'], 
        ecosystem_id, 
        TARGET_PARAMS['min_tenure_days']
    )
    
    # 3. Intersect the lists (Developers must match BOTH criteria)
    # We map ranks to tenure to ensure they exist in both
    candidate_pool = pd.merge(ranks_df, tenure_df, on=['canonical_developer_id', 'ecosystem_id'])

    # 4. Score/Sort Candidates
    # Simple scoring: Higher tenure = Better
    candidate_pool = candidate_pool.sort_values(by='tenure_days', ascending=False)

    # Get the top IDs to save memory before looking up contact info
    top_candidates_ids = candidate_pool['canonical_developer_id'].unique()

    # 5. Fetch Contact Info
    final_list = get_developer_identities(
        top_candidates_ids, 
        DATA_PATHS['identities'], 
        DATA_PATHS['locations'],
        TARGET_PARAMS['target_country']
    )

    # 6. Final Merge to display tenure with contact info
    result = pd.merge(candidate_pool, final_list, on='canonical_developer_id')

    print("\n--- TOP CANDIDATES FOUND ---")
    print(result.head(10))


if __name__ == "__main__":
    main()