from flask import Flask, render_template, request, jsonify, session, send_file
import pandas as pd
import pyarrow.parquet as pq
import sys
import os
import threading
import time
import io
from pathlib import Path
from dotenv import load_dotenv

# Add scripts directory to path
project_root = Path(__file__).resolve().parent
sys.path.insert(0, str(project_root))
sys.path.insert(0, str(project_root / 'scripts'))

from scripts.get_devs import (
    get_ecosystem_id,
    load_filtered_ranks,
    load_filtered_tenure,
    get_developer_identities,
)
from scripts.dev_info_from_db import get_users_from_db, add_users_to_df

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv('FLASK_SECRET_KEY', 'dev-secret-key-change-in-production')
app.config['SESSION_TYPE'] = 'filesystem'

# Configuration
DATA_PATHS = {
    'ranks': '/Volumes/CHARLIE_SSD/open_data/eco_developer_contribution_ranks.parquet',
    'tenures': '/Volumes/CHARLIE_SSD/open_data/eco_developer_tenures.parquet',
    'identities': '/Volumes/CHARLIE_SSD/open_data/canonical_developers.parquet',
    'locations': '/Volumes/CHARLIE_SSD/open_data/canonical_developer_locations.parquet',
    'ecosystems': '/Volumes/CHARLIE_SSD/open_data/ecosystems.parquet',
    'db': '/Volumes/CHARLIE_SSD/open_data/daily_commits.db'
}

# Progress tracking storage (in-memory, cleared on restart)
progress_store = {}

def get_available_ecosystems():
    """Load available ecosystems from parquet file."""
    try:
        df = pd.read_parquet(DATA_PATHS['ecosystems'], columns=['id', 'name'])
        return df['name'].tolist()
    except Exception as e:
        print(f"Error loading ecosystems: {e}")
        return []

def search_developers(params, task_id):
    """Search for developers with progress tracking."""
    try:
        progress_store[task_id] = {
            'status': 'running',
            'step': 'Initializing...',
            'progress': 0,
            'candidates_found': 0,
            'error': None
        }
        
        # Step 1: Get ecosystem ID
        progress_store[task_id]['step'] = f"Looking up ecosystem: {params['ecosystem']}"
        progress_store[task_id]['progress'] = 10
        ecosystem_id = get_ecosystem_id(DATA_PATHS['ecosystems'], params['ecosystem'])
        
        if not ecosystem_id:
            progress_store[task_id]['status'] = 'error'
            progress_store[task_id]['error'] = f"Invalid ecosystem name: {params['ecosystem']}"
            return None
        
        progress_store[task_id]['step'] = f"Found ecosystem ID: {ecosystem_id}"
        
        # Step 2: Filter by Ranks
        progress_store[task_id]['step'] = "Loading and filtering by contribution ranks..."
        progress_store[task_id]['progress'] = 25
        ranks_df = load_filtered_ranks(
            DATA_PATHS['ranks'],
            ecosystem_id,
            params['target_rank']
        )
        
        if ranks_df.empty:
            progress_store[task_id]['status'] = 'error'
            progress_store[task_id]['error'] = "No developers found matching rank criteria."
            return None
        
        progress_store[task_id]['candidates_found'] = len(ranks_df)
        progress_store[task_id]['step'] = f"Found {len(ranks_df)} developers matching rank criteria"
        
        # Step 3: Filter by Tenure
        progress_store[task_id]['step'] = f"Filtering by minimum tenure: {params['min_tenure_days']} days..."
        progress_store[task_id]['progress'] = 50
        tenure_df = load_filtered_tenure(
            DATA_PATHS['tenures'],
            ecosystem_id,
            params['min_tenure_days']
        )
        
        # Step 4: Intersect the lists
        progress_store[task_id]['step'] = "Matching developers by rank and tenure..."
        progress_store[task_id]['progress'] = 60
        candidate_pool = pd.merge(ranks_df, tenure_df, on=['canonical_developer_id', 'ecosystem_id'])
        
        if candidate_pool.empty:
            progress_store[task_id]['status'] = 'error'
            progress_store[task_id]['error'] = "No developers found matching both rank and tenure criteria."
            return None
        
        # Sort by tenure
        candidate_pool = candidate_pool.sort_values(by='tenure_days', ascending=False)
        
        # Limit to 1000
        candidate_pool = candidate_pool.head(1000)
        top_candidates_ids = candidate_pool['canonical_developer_id'].unique()
        
        progress_store[task_id]['candidates_found'] = len(candidate_pool)
        progress_store[task_id]['step'] = f"Found {len(candidate_pool)} matching developers"
        
        # Step 5: Fetch Contact Info
        progress_store[task_id]['step'] = "Loading developer identities and locations..."
        progress_store[task_id]['progress'] = 75
        target_country = params.get('target_country') if params.get('target_country') else None
        final_list = get_developer_identities(
            top_candidates_ids,
            DATA_PATHS['identities'],
            DATA_PATHS['locations'],
            target_country
        )
        
        # Step 6: Final Merge
        progress_store[task_id]['step'] = "Merging developer information..."
        progress_store[task_id]['progress'] = 85
        result = pd.merge(candidate_pool, final_list, on='canonical_developer_id', how='left')
        
        # Step 7: Get user info from database
        progress_store[task_id]['step'] = "Fetching GitHub user information from database..."
        progress_store[task_id]['progress'] = 90
        canonical_developer_ids = result['canonical_developer_id'].tolist()
        user_info = get_users_from_db(DATA_PATHS['db'], canonical_developer_ids)
        result = add_users_to_df(result, user_info)
        
        # Select only the columns we want to display
        display_columns = ['login', 'name', 'tenure_days', 'company', 'location', 'url', 'email']
        # Only include columns that exist
        available_columns = [col for col in display_columns if col in result.columns]
        result = result[available_columns]
        
        progress_store[task_id]['step'] = "Complete!"
        progress_store[task_id]['progress'] = 100
        progress_store[task_id]['status'] = 'complete'
        progress_store[task_id]['result'] = result.to_dict('records')
        progress_store[task_id]['candidates_found'] = len(result)
        
        return result
        
    except Exception as e:
        progress_store[task_id]['status'] = 'error'
        progress_store[task_id]['error'] = f"Error: {str(e)}"
        return None

@app.route('/')
def index():
    """Main page with search form."""
    ecosystems = get_available_ecosystems()
    return render_template('index.html', ecosystems=ecosystems)

@app.route('/api/search', methods=['POST'])
def api_search():
    """Start a search task."""
    data = request.json
    
    # Validation
    if not data.get('ecosystem'):
        return jsonify({'error': 'Ecosystem is required'}), 400
    
    try:
        min_tenure = int(data.get('min_tenure_days', 0))
        if min_tenure <= 0:
            return jsonify({'error': 'Tenure days must be a positive number'}), 400
    except (ValueError, TypeError):
        return jsonify({'error': 'Tenure days must be a valid positive number'}), 400
    
    # Create task
    task_id = f"task_{int(time.time() * 1000)}"
    
    params = {
        'ecosystem': data['ecosystem'],
        'min_tenure_days': min_tenure,
        'target_rank': data.get('target_rank', 'full_time'),
        'target_country': data.get('target_country')
    }
    
    # Start search in background thread
    thread = threading.Thread(target=search_developers, args=(params, task_id))
    thread.daemon = True
    thread.start()
    
    return jsonify({'task_id': task_id})

@app.route('/api/progress/<task_id>')
def api_progress(task_id):
    """Get progress for a task."""
    if task_id not in progress_store:
        return jsonify({'error': 'Task not found'}), 404
    
    progress = progress_store[task_id].copy()
    
    # Don't send the full result in progress updates
    if 'result' in progress:
        progress['result_count'] = len(progress['result'])
        del progress['result']
    
    return jsonify(progress)

@app.route('/api/results/<task_id>')
def api_results(task_id):
    """Get results for a completed task."""
    if task_id not in progress_store:
        return jsonify({'error': 'Task not found'}), 404
    
    if progress_store[task_id]['status'] != 'complete':
        return jsonify({'error': 'Task not complete'}), 400
    
    result = progress_store[task_id]['result']
    return jsonify({'results': result})

@app.route('/api/export/<task_id>')
def api_export(task_id):
    """Export results as CSV."""
    if task_id not in progress_store:
        return jsonify({'error': 'Task not found'}), 404
    
    if progress_store[task_id]['status'] != 'complete':
        return jsonify({'error': 'Task not complete'}), 400
    
    result = progress_store[task_id]['result']
    df = pd.DataFrame(result)
    
    # Create CSV in memory
    output = io.StringIO()
    df.to_csv(output, index=False)
    output.seek(0)
    
    # Create BytesIO for Flask
    mem = io.BytesIO()
    mem.write(output.getvalue().encode('utf-8'))
    mem.seek(0)
    
    return send_file(
        mem,
        mimetype='text/csv',
        as_attachment=True,
        download_name=f'developer_search_results_{task_id}.csv'
    )

if __name__ == '__main__':
    app.run(debug=True, port=5000)
