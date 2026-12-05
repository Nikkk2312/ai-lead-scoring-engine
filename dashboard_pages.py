"""
Additional dashboard page templates for advanced features.
Kanban board, pipeline velocity, workflow builder, champion/challenger,
webhook log, ABM view, marketplace, leaderboard.
"""

KANBAN_CONTENT = """
<p class="text-muted mb-4">Drag a card to another column to change its buying stage. The change is saved at once.</p>
<div class="kanban" id="kanbanBoard">
  {% for stage in ['Target','Awareness','Consideration','Decision','Purchase'] %}
  <div class="kanban-col" data-stage="{{ stage }}" ondragover="event.preventDefault()" ondrop="kanbanDrop(event,'{{ stage }}')">
    <h4>{{ stage }} <span class="cnt">{{ stage_counts[stage] }}</span></h4>
    {% for l in kanban_leads if (l.buying_stage or 'Target') == stage %}
    <div class="kanban-card" draggable="true" ondragstart="kanbanDrag(event,'{{ l.domain }}')" id="kc-{{ l.domain|replace('.','_') }}">
      <div class="kc-name"><a href="/leads/{{ l.domain }}">{{ l.company_name }}</a></div>
      <div class="kc-score">
        <span style="color:{{ l._color }};font-weight:700">{{ l.total_score }}</span>
        <span class="badge badge-{{ l.tier|lower }}" style="font-size:.7em;padding:2px 6px;margin-left:4px">{{ l.tier }}</span>
      </div>
      <div class="kc-meta">{{ l.industry_classified or l.industry or '' }} | {{ l.hq_country or '?' }}</div>
    </div>
    {% endfor %}
  </div>
  {% endfor %}
</div>
<script>
function kanbanDrag(e,domain){e.dataTransfer.setData('text/plain',domain);e.target.classList.add('dragging');}
function kanbanDrop(e,stage){
  e.preventDefault();
  const domain=e.dataTransfer.getData('text/plain');
  document.querySelectorAll('.kanban-card').forEach(c=>c.classList.remove('dragging'));
  const col=e.currentTarget.querySelector('h4 .cnt')?e.currentTarget:e.target.closest('.kanban-col');
  const card=document.getElementById('kc-'+domain.replace(/\\./g,'_'));
  if(!card||!col)return;
  const from=card.closest('.kanban-col');
  fetch('/api/lead/'+encodeURIComponent(domain)+'/stage',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({stage:stage})})
    .then(r=>r.json()).then(d=>{
      if(d.status==='ok'){
        col.appendChild(card);
        [from,col].forEach(c=>{if(c){c.querySelector('h4 .cnt').textContent=c.querySelectorAll('.kanban-card').length;}});
        showToast('Moved '+domain+' to '+stage);
      } else showToast('Not moved: '+(d.error||d.reason||'unknown error'));
    }).catch(()=>showToast('Move failed'));
}
</script>
"""

VELOCITY_CONTENT = """
<div class="kpis">
  <div class="kpi total"><div class="value val-accent">{{ velocity.avg_days_to_hot if velocity.avg_days_to_hot is not none else 'n/a' }}</div><div class="label">Avg Days to Hot</div></div>
  <div class="kpi hot"><div class="value val-hot">{{ velocity.hot_rate }}%</div><div class="label">Hot Lead Rate</div></div>
  <div class="kpi warm"><div class="value val-warm">{{ velocity.hot_of_qualified }}%</div><div class="label">Hot Share of Hot + Warm</div></div>
  <div class="kpi score"><div class="value">{% if velocity.avg_score_change is not none %}{{ '%+.1f'|format(velocity.avg_score_change) }}{% else %}n/a{% endif %}</div><div class="label">Avg Score Change</div></div>
</div>
<p class="text-muted mb-4" style="font-size:.84em">Every number here is worked out from the stored scores and the score history.
  Avg Days to Hot uses leads that started below Hot and reached it in a later run ({{ velocity.became_hot_count }} so far).
  Avg Score Change compares the last two runs of each lead scored more than once ({{ velocity.rescored_count }} so far). Both show n/a until there is data.</p>
<div class="grid-2">
  <div class="card">
    <h3>Stage Conversion Funnel</h3>
    <p class="text-muted" style="font-size:.82em;margin-bottom:10px">Share of all leads that reached each stage or a later one.</p>
    <div class="funnel">
      {% for stage, pct in velocity.funnel %}
      <div class="funnel-step">
        <span style="width:120px;font-size:.82em;color:var(--text2)">{{ stage }}</span>
        <div class="funnel-bar" style="width:{{ [pct, 8]|max }}%;background:{{ stage_colors[loop.index0 % 5] }}">{{ pct }}%</div>
      </div>
      {% endfor %}
    </div>
  </div>
  <div class="card">
    <h3>Win/Loss Analysis</h3>
    {% if velocity.winloss.reviewed == 0 %}<p class="text-muted" style="font-size:.84em">No sales feedback yet. Use the Accept, Reject, Too High and Too Low buttons on a lead page.</p>{% endif %}
    <div class="chart-box"><canvas id="winLossChart"></canvas></div>
  </div>
</div>
<div class="card">
  <h3>Pipeline Velocity by Stage</h3>
  <div class="tbl-wrap"><table>
    <thead><tr><th>Stage</th><th>Leads</th><th>Avg Score</th><th>Avg Days Since First Scored</th><th>Reached Next Stage</th></tr></thead>
    <tbody>
    {% for s in velocity.stage_details %}
    <tr><td><span class="badge badge-{{ s.stage|lower }}">{{ s.stage }}</span></td>
        <td>{{ s.count }}</td><td>{{ s.avg_score }}</td><td>{{ s.avg_days if s.avg_days is not none else '-' }}</td>
        <td>{% if s.conversion_pct is not none %}{{ s.conversion_pct }}%{% else %}-{% endif %}</td></tr>
    {% endfor %}
    </tbody>
  </table></div>
</div>
<script>
const wl={{ winloss_json|safe }};
new Chart(document.getElementById('winLossChart'),{type:'doughnut',data:{
  labels:['Accepted','Rejected','Too High','Too Low'],
  datasets:[{data:[wl.accept||0,wl.reject||0,wl.too_high||0,wl.too_low||0],
    backgroundColor:['#22c55e','#ef4444','#f59e0b','#3b82f6'],borderWidth:0}]},
  options:{cutout:'60%',plugins:{legend:{position:'bottom',labels:{color:'#94a3b8',padding:12,usePointStyle:true}}}}});
</script>
"""

MARKETPLACE_CONTENT = """
<h3 class="mb-4">Integration Marketplace</h3>
<p class="text-muted mb-4">Connect your lead scoring engine with your favorite tools. "Connected" and "Not set up" follow the keys in your .env file.
  "Via webhook" tools use <code>/api/webhook</code>. "CSV import" tools work through <a href="/import">Import Leads</a>. Details for Sheets, HubSpot and webhooks are on the <a href="/integrations">setup page</a>.</p>
<div class="mkt-grid">
  {% for i in integrations_list %}
  <div class="mkt-card">
    <div class="mono">{{ i.abbr }}</div>
    <div class="mkt-name">{{ i.name }}</div>
    <div class="mkt-desc">{{ i.description }}</div>
    <div class="mkt-status {{ 'mkt-on' if i.connected else 'mkt-off' }}">{{ i.status }}</div>
  </div>
  {% endfor %}
</div>
"""

WORKFLOW_CONTENT = """
<div class="grid-2" style="grid-template-columns:minmax(0,1.7fr) minmax(0,1fr)">
  <div class="card">
    <h3>Active Workflow Rules</h3>
    <p class="text-muted mb-4">Automate actions based on lead scoring events. Rules run each time a lead is scored (command line, Import page or webhook).</p>
    <div class="wf-canvas">
      {% for rule in rules %}
      <div style="display:flex;align-items:center;flex-wrap:wrap;margin-bottom:12px;gap:4px">
        <div class="wf-node wf-trigger"><div class="wf-type">Trigger</div><div class="wf-label">{{ rule.trigger_label }}</div></div>
        <span class="wf-arrow">then</span>
        <div class="wf-node wf-condition"><div class="wf-type">Condition</div><div class="wf-label">{{ rule.condition_label }}</div></div>
        <span class="wf-arrow">then</span>
        <div class="wf-node wf-action"><div class="wf-type">Action</div><div class="wf-label">{{ rule.action_label }}</div></div>
        <span style="margin-left:auto;display:flex;gap:6px;align-items:center">
          <span class="badge {{ 'mkt-on' if rule.enabled else 'mkt-off' }}">{{ 'Active' if rule.enabled else 'Paused' }}</span>
          {% if role in ('admin', 'editor') %}
          <form method="POST" action="/workflows" style="margin:0"><input type="hidden" name="form_action" value="toggle"><input type="hidden" name="index" value="{{ loop.index0 }}">
            <button class="btn btn-outline btn-sm">{{ 'Pause' if rule.enabled else 'Resume' }}</button></form>
          <form method="POST" action="/workflows" style="margin:0" onsubmit="return confirm('Delete this rule?')"><input type="hidden" name="form_action" value="delete"><input type="hidden" name="index" value="{{ loop.index0 }}">
            <button class="btn btn-outline btn-sm">Delete</button></form>
          {% endif %}
        </span>
      </div>
      {% else %}
      <p class="text-muted">No rules yet. Add one on the right.</p>
      {% endfor %}
    </div>
  </div>
  <div>
    <div class="card">
      <h3>Create Rule</h3>
      <form method="POST" action="/workflows">
        <input type="hidden" name="form_action" value="add">
        <div class="form-row" style="flex-direction:column;gap:10px">
          <select name="trigger" style="background:var(--surface);color:var(--text);border:1px solid var(--border);padding:8px 14px;border-radius:8px;font-size:.85em">
            {% for key, label in triggers.items() %}<option value="{{ key }}">{{ label }}</option>{% endfor %}
          </select>
          <select name="condition" style="background:var(--surface);color:var(--text);border:1px solid var(--border);padding:8px 14px;border-radius:8px;font-size:.85em">
            {% for key, label in conditions.items() %}<option value="{{ key }}">{{ label }}</option>{% endfor %}
          </select>
          <select name="action" style="background:var(--surface);color:var(--text);border:1px solid var(--border);padding:8px 14px;border-radius:8px;font-size:.85em">
            {% for key, label in actions.items() %}<option value="{{ key }}">{{ label }}</option>{% endfor %}
          </select>
          <button class="btn btn-primary btn-sm">Add Rule</button>
        </div>
      </form>
      <p class="text-muted mt-2" style="font-size:.82em">Slack, email and CRM actions are skipped, with a note in the list below, until that tool is set up in .env. "Add to Watchlist" and "Assign to Rep" work out of the box.</p>
    </div>
    <div class="card">
      <h3>Nurture Triggers</h3>
      <p class="text-muted">Ideas for sequences to build in your own email tool. The engine does not send these.</p>
      <div style="margin-top:12px">
        {% for trigger in nurture_triggers %}
        <div style="display:flex;align-items:center;gap:8px;padding:8px 0;border-bottom:1px solid rgba(30,41,59,.3);font-size:.85em">
          <span class="badge" style="background:rgba(99,102,241,.1);color:#a5b4fc">{{ trigger.event }}</span>
          <span class="text-muted">then</span>
          <span>{{ trigger.action }}</span>
          <span style="margin-left:auto" class="text-muted">{{ trigger.delay }}</span>
        </div>
        {% endfor %}
      </div>
    </div>
  </div>
</div>
<div class="card">
  <h3>Recent Rule Activity</h3>
  {% if rule_runs %}
  <div class="tbl-wrap"><table>
    <thead><tr><th>Time</th><th>Lead</th><th>Rule</th><th>Result</th><th>Note</th></tr></thead>
    <tbody>{% for r in rule_runs %}
    <tr><td class="text-muted">{{ (r.created_at or '')[:16] }}</td><td><a href="/leads/{{ r.entity_id }}">{{ r.entity_id }}</a></td>
        <td>{{ r.details.rule }}</td>
        <td><span class="badge {{ 'badge-completed' if r.details.status == 'done' else 'badge-hot' if r.details.status == 'failed' else 'mkt-off' }}">{{ r.details.status }}</span></td>
        <td class="text-muted">{{ r.details.note }}</td></tr>
    {% endfor %}</tbody>
  </table></div>
  {% else %}
  <p class="text-muted">No rule has fired yet. Rules fire when a lead is scored and matches a trigger and a condition.</p>
  {% endif %}
</div>
"""

CHAMPION_CONTENT = """
{% macro acc(m) -%}{% if m.accuracy is not none %}{{ m.accuracy }}%{% else %}n/a{% endif %}{%- endmacro %}
<div class="kpis">
  <div class="kpi total"><div class="value val-accent">{{ champion.leads_scored }}</div><div class="label">Leads Compared</div></div>
  <div class="kpi hot"><div class="value" style="font-size:1.2em">{{ champion.name }}</div><div class="label">Champion</div></div>
  <div class="kpi warm"><div class="value" style="font-size:1.2em">{{ challenger.name }}</div><div class="label">Challenger</div></div>
  <div class="kpi score"><div class="value">{{ tier_changes }}</div><div class="label">Leads That Change Tier</div></div>
</div>
<p class="text-muted mb-4" style="font-size:.84em">The champion is the model in use now. The challenger is a second set of weights tried on the same stored leads, with nothing fetched again.
  "Agrees with sales feedback" counts leads marked Accept that the model puts in Hot or Warm, and leads marked Reject that it puts in Cold. It shows n/a until leads have Accept or Reject feedback.</p>
<div class="grid-2">
  {% for label, m in [('Champion Model', champion), ('Challenger Model', challenger)] %}
  <div class="card">
    <h3>{{ label }}</h3>
    <p><strong>{{ m.name }}</strong></p>
    <p class="text-muted mt-2">Fit: {{ m.fit_w }}% | Engagement: {{ m.eng_w }}% | Intent: {{ m.int_w }}%</p>
    <p class="mt-2">Hot: {{ m.hot }} | Warm: {{ m.warm }} | Cold: {{ m.cold }} | Avg score: {{ m.avg_score }}</p>
    <p class="mt-2">Agrees with sales feedback: {{ acc(m) }}{% if m.judged %} ({{ m.judged }} reviewed leads){% endif %}</p>
    <div class="dim-bars mt-4">
      <div class="dim-bar"><span class="lbl">Fit</span>
        <div class="track"><div class="fill fill-fit" style="width:{{ m.fit_w }}%"></div></div>
        <span class="pct" style="color:#818cf8">{{ m.fit_w }}%</span></div>
      <div class="dim-bar"><span class="lbl">Engagement</span>
        <div class="track"><div class="fill fill-eng" style="width:{{ m.eng_w }}%"></div></div>
        <span class="pct" style="color:#fbbf24">{{ m.eng_w }}%</span></div>
      <div class="dim-bar"><span class="lbl">Intent</span>
        <div class="track"><div class="fill fill-int" style="width:{{ m.int_w }}%"></div></div>
        <span class="pct" style="color:#4ade80">{{ m.int_w }}%</span></div>
    </div>
    {% if label == 'Challenger Model' and role in ('admin', 'editor') %}
    <form method="POST" action="/champion-challenger" class="form-row">
      <input type="hidden" name="action" value="set_challenger">
      <select name="template">
        {% for key in templates %}<option value="{{ key }}" {% if key == challenger_key %}selected{% endif %}>{{ key|replace('_',' ')|title }}</option>{% endfor %}
      </select>
      <button class="btn btn-outline btn-sm">Try this model</button>
    </form>
    {% if same_model %}<p class="text-muted mt-2" style="font-size:.84em">This is the same as the champion. Pick another model to compare.</p>
    {% else %}
    <form method="POST" action="/champion-challenger" class="mt-4" onsubmit="return confirm('Make the challenger the live model? Stored leads are re-tiered at once.')">
      <input type="hidden" name="action" value="promote">
      <button class="btn btn-primary btn-sm">Promote Challenger</button>
    </form>
    {% endif %}
    {% endif %}
  </div>
  {% endfor %}
</div>
<div class="card">
  <h3>Leads That Would Move</h3>
  {% if movers %}
  <div class="tbl-wrap"><table>
    <thead><tr><th>Company</th><th>Champion</th><th>Challenger</th><th>Change</th></tr></thead>
    <tbody>{% for m in movers %}
    <tr><td><a href="/leads/{{ m.domain }}">{{ m.company_name }}</a></td>
        <td>{{ m.champion_score }} <span class="badge badge-{{ m.champion_tier|lower }}">{{ m.champion_tier }}</span></td>
        <td>{{ m.challenger_score }} <span class="badge badge-{{ m.challenger_tier|lower }}">{{ m.challenger_tier }}</span></td>
        <td>{{ '%+d'|format(m.delta) }}{% if m.tier_changed %} <span class="text-muted">(tier changes)</span>{% endif %}</td></tr>
    {% endfor %}</tbody>
  </table></div>
  {% else %}
  <p class="text-muted">No lead changes score or tier between these two models.</p>
  {% endif %}
</div>
<div class="card">
  <h3>Model Version History</h3>
  {% if history %}
  <div class="tbl-wrap"><table>
    <thead><tr><th>When</th><th>Promoted</th><th>Weights</th><th>By</th></tr></thead>
    <tbody>{% for h in history %}
    <tr><td class="text-muted">{{ (h.created_at or '')[:16] }}</td><td>{{ (h.entity_id or '')|replace('_',' ')|title }}</td>
        <td style="font-size:.82em">F:{{ ((h.details.fit_weight or 0) * 100)|round|int }}% E:{{ ((h.details.engagement_weight or 0) * 100)|round|int }}% I:{{ ((h.details.intent_weight or 0) * 100)|round|int }}%</td>
        <td>{{ h.username }}</td></tr>
    {% endfor %}</tbody>
  </table></div>
  {% else %}
  <p class="text-muted">No challenger has been promoted yet.</p>
  {% endif %}
</div>
"""

WEBHOOK_LOG_CONTENT = """
<div class="card">
  <h3>Webhook Event Log</h3>
  <p class="text-muted mb-4">Recent webhook deliveries and API calls that changed data. Read from the audit log.</p>
  {% if events %}
  <div class="tbl-wrap"><table>
    <thead><tr><th>Time</th><th>Type</th><th>Endpoint</th><th>Status</th><th>Duration</th><th>By</th><th>Payload</th></tr></thead>
    <tbody>{% for e in events %}
    <tr><td class="text-muted">{{ e.time }}</td><td>{{ e.type|replace('_',' ') }}</td><td><code>{{ e.endpoint }}</code></td>
        <td><span class="badge {{ 'badge-completed' if e.status == 200 else 'badge-hot' }}">{{ e.status }}</span></td>
        <td>{% if e.duration_ms is not none %}{{ e.duration_ms }}ms{% else %}-{% endif %}</td>
        <td>{{ e.user }}</td>
        <td style="max-width:260px;overflow:hidden;text-overflow:ellipsis;font-size:.78em">{{ e.payload_preview }}</td></tr>
    {% endfor %}</tbody>
  </table></div>
  {% else %}
  <div class="empty"><p>No webhook events recorded yet. Events appear here when webhooks are triggered.</p></div>
  {% endif %}
</div>
"""

ABM_CONTENT = """
<div class="kpis">
  <div class="kpi total"><div class="value val-accent">{{ accounts|length }}</div><div class="label">Accounts</div></div>
  <div class="kpi hot"><div class="value val-hot">{{ hot_accounts }}</div><div class="label">Hot Accounts</div></div>
  <div class="kpi score"><div class="value">{{ '%.1f'|format(avg_account_score) }}</div><div class="label">Avg Account Score</div></div>
</div>
<div class="card">
  <h3>Account-Based Scoring</h3>
  <p class="text-muted mb-4">Leads grouped by parent account with aggregate scoring. Domains that share a name (acme.com and acme.io) count as one account.</p>
  <div class="tbl-wrap"><table>
    <thead><tr><th>Account</th><th>Leads</th><th>Avg Score</th><th>Top Tier</th><th>Industry</th><th>Stage</th></tr></thead>
    <tbody>{% for a in accounts %}
    <tr><td><a href="/leads/{{ a.domain }}"><strong>{{ a.name }}</strong></a></td>
        <td>{{ a.lead_count }}</td>
        <td><span style="color:{{ a.color }};font-weight:700">{{ a.avg_score }}</span>{% if a.lead_count > 1 %} <span class="text-muted" style="font-size:.78em">{{ a.domains|join(', ') }}</span>{% endif %}</td>
        <td><span class="badge badge-{{ a.top_tier|lower }}">{{ a.top_tier }}</span></td>
        <td>{{ a.industry }}</td>
        <td><span class="badge badge-{{ a.stage|lower }}">{{ a.stage }}</span></td></tr>
    {% endfor %}</tbody>
  </table></div>
</div>
"""

LEADERBOARD_CONTENT = """
<div class="grid-2">
  <div class="card">
    <h3>Scoring Leaderboard</h3>
    <p class="text-muted mb-4">Top performing leads by composite score.</p>
    {% for i, l in enumerate(leaders) %}
    <div class="lb-row">
      <div class="lb-rank {{ 'lb-gold' if i==0 else 'lb-silver' if i==1 else 'lb-bronze' if i==2 else '' }}">{{ i+1 }}</div>
      <div class="lb-info">
        <div><a href="/leads/{{ l.domain }}"><strong>{{ l.company_name }}</strong></a></div>
        <div class="text-muted" style="font-size:.78em">{{ l.industry_classified or l.industry or '' }} | {{ l.hq_country or '' }}</div>
      </div>
      <div class="lb-score-val" style="color:{{ l._color }}">{{ l.total_score }}</div>
    </div>
    {% endfor %}
  </div>
  <div class="card">
    <h3>Score Achievements</h3>
    <p class="text-muted mb-4">Milestones and badges earned.</p>
    {% for badge in badges %}
    <div style="display:flex;align-items:center;gap:12px;padding:8px 0;border-bottom:1px solid rgba(30,41,59,.3)">
      <span style="width:14px;height:14px;border-radius:50%;flex:none;background:{{ 'var(--cold)' if badge.earned else 'var(--border)' }}"></span>
      <div>
        <div style="font-weight:600;font-size:.88em">{{ badge.name }}</div>
        <div class="text-muted" style="font-size:.78em">{{ badge.description }}</div>
      </div>
      {% if badge.earned %}<span class="badge mkt-on" style="margin-left:auto">Earned</span>{% else %}<span class="badge mkt-off" style="margin-left:auto">Not yet</span>{% endif %}
    </div>
    {% endfor %}
  </div>
</div>
"""

GEO_CONTENT = """
<div class="card">
  <h3>Geographic Distribution</h3>
  <p class="text-muted mb-4">Lead scores by country and region.</p>
  <div class="tbl-wrap"><table>
    <thead><tr><th>Country</th><th>Leads</th><th>Avg Score</th><th>Hot</th><th>Warm</th><th>Cold</th><th>Top Industry</th></tr></thead>
    <tbody>{% for g in geo_data %}
    <tr><td><strong>{{ g.country }}</strong></td>
        <td>{{ g.count }}</td>
        <td><span style="font-weight:700">{{ g.avg_score }}</span></td>
        <td class="val-hot">{{ g.hot }}</td>
        <td class="val-warm">{{ g.warm }}</td>
        <td class="val-cold">{{ g.cold }}</td>
        <td>{{ g.top_industry }}</td></tr>
    {% endfor %}</tbody>
  </table></div>
</div>
<div class="card">
  <h3>Region Heatmap</h3>
  <div class="chart-box"><canvas id="geoBarChart"></canvas></div>
</div>
<script>
const gd={{ geo_json|safe }};
new Chart(document.getElementById('geoBarChart'),{type:'bar',data:{
  labels:gd.map(g=>g.country),
  datasets:[
    {label:'Hot',data:gd.map(g=>g.hot),backgroundColor:'#ef4444',borderRadius:4},
    {label:'Warm',data:gd.map(g=>g.warm),backgroundColor:'#f59e0b',borderRadius:4},
    {label:'Cold',data:gd.map(g=>g.cold),backgroundColor:'#22c55e',borderRadius:4}]},
  options:{scales:{x:{stacked:true,grid:{display:false},ticks:{color:'#64748b'}},
    y:{stacked:true,grid:{color:'rgba(30,41,59,.5)'},ticks:{color:'#64748b'}}},
    plugins:{legend:{labels:{color:'#94a3b8',usePointStyle:true}}}}});
</script>
"""

IMPORT_CONTENT = """
<div id="jobBox" class="card" style="{{ '' if job.state in ('running', 'done', 'failed') else 'display:none' }}">
  <h3>Scoring Job</h3>
  <p id="jobText">{% if job.state == 'running' %}Scoring {{ job.done }} of {{ job.total }}...{% elif job.state == 'done' %}{{ job.message }} Hot: {{ job.hot }}, Warm: {{ job.warm }}, Cold: {{ job.cold }}{% if job.errors %}, errors: {{ job.errors }}{% endif %}.{% elif job.state == 'failed' %}{{ job.message }}{% endif %}</p>
  <div style="height:8px;background:var(--border);border-radius:4px;overflow:hidden;margin:10px 0">
    <div id="jobBar" style="height:100%;width:{{ (job.done * 100 // job.total) if job.total else 0 }}%;background:var(--accent)"></div></div>
  <p id="jobLinks">{% if job.state == 'done' and job.run_id %}<a class="btn btn-primary btn-sm" href="/runs/{{ job.run_id }}">See the results</a> <a class="btn btn-outline btn-sm" href="/leads">All leads</a>{% endif %}</p>
</div>
<div class="grid-2">
  <div class="card">
    <h3>Import Leads</h3>
    <p class="text-muted mb-4">Upload a CSV file to score new leads. It needs a header row with a company name column and a domain (or website) column.
      Up to {{ max_leads }} leads per upload are scored here; use the command line for bigger lists.</p>
    <form method="POST" action="/import" enctype="multipart/form-data">
      <div class="form-row" style="flex-direction:column;gap:12px">
        <div>
          <label class="text-muted" style="font-size:.82em">CSV File</label>
          <input type="file" name="csv_file" accept=".csv,text/csv" required style="margin-top:4px;width:100%">
        </div>
        <div>
          <label class="text-muted" style="font-size:.82em">ICP Profile</label>
          <select name="icp" style="background:var(--surface);color:var(--text);border:1px solid var(--border);padding:8px 14px;border-radius:8px;font-size:.85em;width:100%">
            {% for key, icp in icps.items() %}
            <option value="{{ key }}">{{ icp.name }}</option>
            {% endfor %}
          </select>
        </div>
        <details>
          <summary class="text-muted" style="font-size:.82em;cursor:pointer">Custom column names (only if your headers are not recognised)</summary>
          <div class="form-row">
            <input name="company_col" placeholder="Company column name">
            <input name="domain_col" placeholder="Domain column name">
          </div>
        </details>
        <label class="text-muted" style="font-size:.82em"><input type="checkbox" name="fast" value="1"> Fast mode (skip the news lookups)</label>
        <button class="btn btn-primary" {% if job.state == 'running' or role not in ('admin', 'editor') %}disabled{% endif %}>Upload &amp; Score</button>
      </div>
    </form>
    <p class="text-muted mt-4" style="font-size:.82em">Each real company takes a few seconds: its website is read, then public data is looked up.
      {% if not llm_on %}LLM reasoning is off, so scores use the fit, engagement and intent rules only.{% endif %}
      Need a file to try? <a href="/import/sample.csv">Download the sample CSV</a>.</p>
  </div>
  <div class="card">
    <h3>Field Mapping Templates</h3>
    <p class="text-muted mb-4">Column names from these export formats are recognised automatically. There is nothing to choose.</p>
    <div class="tbl-wrap"><table>
      <thead><tr><th>Template</th><th>Company Name Column</th><th>Domain Column</th><th>Extra Fields</th></tr></thead>
      <tbody>
      {% for t in templates %}
      <tr><td><strong>{{ t.name }}</strong></td><td><code>{{ t.company_col }}</code></td>
          <td><code>{{ t.domain_col }}</code></td><td class="text-muted">{{ t.extras }}</td></tr>
      {% endfor %}
      </tbody>
    </table></div>
  </div>
</div>
<script>
(function(){
  let state={{ job.state|tojson }};
  if(state!=='running')return;
  const box=document.getElementById('jobBox'),text=document.getElementById('jobText'),bar=document.getElementById('jobBar');
  const timer=setInterval(()=>{
    fetch('/api/import/status').then(r=>r.json()).then(j=>{
      if(j.state==='running'){
        text.textContent='Scoring '+j.done+' of '+j.total+(j.current?': '+j.current:'')+'...';
        bar.style.width=(j.total?Math.round(j.done*100/j.total):0)+'%';
      } else { clearInterval(timer); location.reload(); }
    }).catch(()=>{});
  },2000);
})();
</script>
"""
