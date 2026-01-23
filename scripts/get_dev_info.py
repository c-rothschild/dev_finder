import requests
import time
import pandas as pd

def get_github_users_by_node_ids_query(node_ids, api_token):
    """
    Fetches a list of GitHub users based on their GraphQL Node IDs.
    Includes the original node_id in each result (even if None).
    """

    if len(node_ids) > 100:
        print(f"Error: up to 100 node_ids can be inputted, but found {len(node_ids)}")
        return [None] * 100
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

    response = requests.post(
        url, 
        json={'query': query, 'variables': variables}, 
        headers=headers
    )

    if response.status_code == 200:
        data = response.json()
        if "errors" in data:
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
        
        return results
    else:
        response.raise_for_status()

#TODO: need better batching for api requests
def get_github_users_by_node_ids(node_ids, api_token):
    users = []
    batch_size = 100
    for i in range(0, len(node_ids), batch_size):
        users_batch = get_github_users_by_node_ids_query(node_ids[i:i+batch_size], api_token)
        users.extend(users_batch)
        time.sleep(.3)
        
    return users

def add_users_to_df(df, users):
    user_info_columns = pd.DataFrame(users)
    
    results_df = df.merge(
        user_info_columns,
        on='primary_github_user_id',
        how='left'
    )
    return results_df