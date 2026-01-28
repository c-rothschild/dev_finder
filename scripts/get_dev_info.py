import requests
import time
import pandas as pd
from tqdm.notebook import tqdm
import sqlite3

def get_github_users_by_node_ids_query(node_ids, api_token, max_retries=5):
    """
    Fetches a list of GitHub users based on their GraphQL Node IDs.
    Includes the original node_id in each result (even if None).
    Implements retry logic with exponential backoff for rate limit errors.
    
    Returns:
        tuple: (results, rate_limit_info) where rate_limit_info is a dict with
               'remaining', 'reset_time', 'limit', 'used'
    """

    if len(node_ids) > 100:
        print(f"Error: up to 100 node_ids can be inputted, but found {len(node_ids)}")
        return [None] * 100, {}
    
    url = "https://api.github.com/graphql"
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }

    # The GraphQL query using the 'nodes' field
    query = """
    query GetMultipleUsers($ids: [ID!]!) {
      nodes(ids: $ids) {
        ... on User {
          id
          login
          name
          company
          location
          url
          email
        }
      }
    }
    """

    variables = {
        "ids": node_ids
    }

    # Retry logic with exponential backoff
    for attempt in range(max_retries):
        response = requests.post(
            url, 
            json={'query': query, 'variables': variables}, 
            headers=headers
        )

        # Extract rate limit info from headers
        rate_limit_info = {
            'remaining': int(response.headers.get('X-RateLimit-Remaining', 0)),
            'reset_time': int(response.headers.get('X-RateLimit-Reset', 0)),
            'limit': int(response.headers.get('X-RateLimit-Limit', 5000)),
            'used': int(response.headers.get('X-RateLimit-Used', 0))
        }

        # Handle rate limit errors (403 or 429)
        if response.status_code == 403 or response.status_code == 429:
            reset_time = rate_limit_info['reset_time']
            current_time = int(time.time())
            wait_time = max(reset_time - current_time + 5, 60)  # Wait until reset + 5s buffer, min 60s
            
            if attempt < max_retries - 1:
                print(f"Rate limit exceeded. Waiting {wait_time} seconds until reset...")
                time.sleep(wait_time)
                continue
            else:
                response.raise_for_status()

        if response.status_code == 200:
            data = response.json()
            if "errors" in data:
                # Check if errors are rate limit related
                error_messages = [err.get('message', '') for err in data.get('errors', [])]
                if any('rate limit' in msg.lower() for msg in error_messages):
                    if attempt < max_retries - 1:
                        reset_time = rate_limit_info['reset_time']
                        current_time = int(time.time())
                        wait_time = max(reset_time - current_time + 5, 60)
                        print(f"Rate limit error in GraphQL response. Waiting {wait_time} seconds...")
                        time.sleep(wait_time)
                        continue
                
                print("Errors returned from GraphQL:", data["errors"])
            
            # Get the results (may include None values)
            nodes = data['data']['nodes']
            
            # Add the original node_id to each result
            # Results are returned in the same order as input IDs
            results = []
            for i, node in enumerate(nodes):
                if node is not None:
                    # Add the original node_id to the result
                    node['primary_github_user_id'] = node_ids[i]
                    results.append(node)
                else:
                    # Optionally, you could create a dict with just the node_id for None results
                    results.append({
                        'id': None,
                        'login': None,
                        'name': None,
                        'company': None,
                        'location': None,
                        'url': None,
                        'email': None,
                        'primary_github_user_id': node_ids[i]
                        })
            
            return results, rate_limit_info
        else:
            # For other errors, raise immediately
            response.raise_for_status()
    
    # If we've exhausted retries, raise the last response
    response.raise_for_status()

def get_github_users_by_node_ids(node_ids, api_token, batch_size=100, min_rate_limit_buffer=100):
    """
    Fetches GitHub users by node IDs with intelligent rate limiting.
    
    Args:
        node_ids: List of GitHub node IDs to fetch
        api_token: GitHub API token
        batch_size: Number of node IDs to fetch per request (max 100)
        min_rate_limit_buffer: Minimum remaining rate limit points before throttling
    
    Returns:
        List of user dictionaries
    """
    users = []
    total_batches = (len(node_ids) + batch_size - 1) // batch_size
    
    # Track rate limit state
    last_reset_time = 0
    rate_limit_remaining = 5000  # Initial assumption
    
    with tqdm(total=len(node_ids), desc="Fetching users", unit="user") as pbar:
        for i in range(0, len(node_ids), batch_size):
            batch = node_ids[i:i+batch_size]
            
            # Check if we need to wait due to rate limits
            current_time = int(time.time())
            if rate_limit_remaining < min_rate_limit_buffer:
                # Calculate wait time based on reset time
                if last_reset_time > current_time:
                    wait_time = last_reset_time - current_time + 5  # 5s buffer
                    print(f"\nRate limit low ({rate_limit_remaining} remaining). Waiting {wait_time}s...")
                    time.sleep(wait_time)
                else:
                    # Conservative wait if we don't have reset time info
                    wait_time = 60
                    print(f"\nRate limit low ({rate_limit_remaining} remaining). Waiting {wait_time}s...")
                    time.sleep(wait_time)
            
            # Make the request with retry logic
            users_batch, rate_limit_info = get_github_users_by_node_ids_query(
                batch, 
                api_token
            )
            users.extend(users_batch)
            
            # Update rate limit tracking
            rate_limit_remaining = rate_limit_info.get('remaining', 0)
            last_reset_time = rate_limit_info.get('reset_time', 0)
            
            # Adaptive throttling: wait longer if rate limit is getting low
            if rate_limit_remaining < min_rate_limit_buffer * 2:
                # More aggressive throttling when approaching limit
                sleep_time = 1.0
            elif rate_limit_remaining < min_rate_limit_buffer * 5:
                # Moderate throttling
                sleep_time = 0.5
            else:
                # Minimal throttling when we have plenty of headroom
                sleep_time = 0.1
            
            time.sleep(sleep_time)
            
            # Update progress bar
            pbar.update(len(batch))
            
            # Log rate limit status periodically
            if (i // batch_size) % 100 == 0:
                pbar.set_postfix({
                    'rate_limit': rate_limit_remaining,
                    'batch': f"{i//batch_size + 1}/{total_batches}"
                })
        
    return users

def add_users_to_df(df, users):
    user_info_columns = pd.DataFrame(users)
    
    results_df = df.merge(
        user_info_columns,
        on='primary_github_user_id',
        how='left'
    )
    return results_df

def get_users_from_db(db_filepath, developer_ids):
    conn = sqlite3.connect(db_filepath)
    cur = conn.cursor()

    placeholders = ','.join('?' * len(developer_ids))

    cur.execute(f"""
        SELECT * FROM user_info
        WHERE canonical_developer_id IN ({placeholders})
    """, developer_ids)

    rows = [dict(row) for row in cur.fetchall()]

    conn.close()

