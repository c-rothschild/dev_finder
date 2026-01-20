import requests

def get_github_users_by_node_ids_query(node_ids, api_token):
    """
    Fetches a list of GitHub users based on their GraphQL Node IDs.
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
        
        # Filter out None results (in case an ID was invalid or not a User)
        return [node for node in data['data']['nodes'] if node is not None]
    else:
        response.raise_for_status()

def get_github_users_by_node_ids(node_ids, api_token):
    users = []
    batch_size = 100
    for i in range(0, len(node_ids), batch_size):
        users_batch = get_github_users_by_node_ids_query(node_ids[i:i+batch_size], api_token)
        users.extend(users_batch)
    return users