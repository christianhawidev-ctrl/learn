import os, tempfile, sys, json, base64, re
root=tempfile.mkdtemp(prefix='learn-full-regression-')
os.environ['AURASCAN_DATA']=root
os.environ['SCHOOL_HUB_RATE_LIMIT']='1000'
os.environ['SCHOOL_HUB_PUBLIC_URL']='https://school.example'
sys.path.insert(0,'aurascan')
from fastapi.testclient import TestClient
from app import main as core
from app import school_hub as sh
core.init_db(); sh.init_db()
checks=0
with TestClient(core.app) as client:
    def req(method,path,token=None,expected=200,**kw):
        global checks
        headers=kw.pop('headers',{})
        if token: headers['Authorization']='Bearer '+token
        r=client.request(method,path,headers=headers,**kw)
        if r.status_code != expected:
            raise AssertionError(f'{method} {path}: expected {expected}, got {r.status_code}: {r.text[:1200]}')
        checks += 1
        return r
    def js(method,path,token=None,expected=200,**kw):
        return req(method,path,token,expected,**kw).json()
    def register(name,slug):
        d=js('POST','/api/school-hub/register-school',json={'name':name,'admin_name':'Admin '+name,'username':'admin','password':'password123','slug':slug})
        return d['token'],d['user'],d['school']
    def login(slug,username,password='password123',expected=200):
        return js('POST','/api/school-hub/login',json={'school_slug':slug,'username':username,'password':password},expected=expected)
    def user(token,username,role,**kw):
        return js('POST','/api/school-hub/users',token,json={'full_name':username,'username':username,'password':'password123','role':role,**kw})
    def bootstrap(token): return js('GET','/api/school-hub/bootstrap',token)
    a,au,aschool=register('Alpha School','alpha')
    b,bu,bschool=register('Beta School','beta')
    ca=js('POST','/api/school-hub/classes',a,json={'name':'Alpha A'})['id']
    ca2=js('POST','/api/school-hub/classes',a,json={'name':'Alpha B'})['id']
    cb=js('POST','/api/school-hub/classes',b,json={'name':'Beta A'})['id']
    t1=user(a,'teacher1','teacher',class_id=ca)['user']
    t2=user(a,'teacher2','teacher',class_id=ca)['user']
    s1=user(a,'student1','student',class_id=ca)['user']
    s2=user(a,'student2','student',class_id=ca)['user']
    s3=user(a,'student3','student',class_id=ca2)['user']
    sb=user(b,'studentb','student',class_id=cb)['user']
    p1=user(a,'parent1','parent')['user']
    p2=user(a,'parent2','parent')['user']
    js('POST',f"/api/school-hub/parents/{p1['id']}/links",a,json={'student_ids':[s1['id']]})
    # Explicit custom roles and role defaults.
    custom_plain=user(a,'customplain','custom',position='Coordinator')['user']
    custom_time=user(a,'customtime','custom',position='Timetable coordinator',permissions=['manage_timetable'])['user']
    custom_people=user(a,'custompeople','custom',position='People coordinator',permissions=['manage_users'])['user']
    custom_grades=user(a,'customgrades','custom',position='Grading coordinator',permissions=['manage_grading'])['user']
    custom_reports=user(a,'customreports','custom',position='Reports coordinator',permissions=['manage_reports'])['user']
    welfare=user(a,'welfare','deputy_welfare')['user']
    # A teacher cannot create another staff account; a custom manager without a grant cannot either.
    at=login('alpha','teacher1')['token']
    req('POST','/api/school-hub/users',at,expected=403,json={'full_name':'Bad teacher','username':'badteacher','password':'password123','role':'teacher'})
    req('POST','/api/school-hub/users',login('alpha','customplain')['token'],expected=403,json={'full_name':'Bad custom','username':'badcustom','password':'password123','role':'teacher'})
    req('POST','/api/school-hub/users',a,expected=400,json={'full_name':'Bad parent','username':'badparent','password':'password123','role':'parent','permissions':['manage_finance']})
    # People manager can manage people but not classes or grant permissions.
    cp=login('alpha','custompeople')['token']
    new_staff=user(cp,'peoplecreated','teacher')['user']
    req('POST','/api/school-hub/classes',cp,expected=403,json={'name':'Not allowed'})
    req('PUT',f"/api/school-hub/users/{new_staff['id']}",cp,expected=403,json={'permissions':['manage_finance']})
    # Welfare has read access but no management permissions.
    aw=login('alpha','welfare')['token']
    req('PUT','/api/school-hub/settings',aw,expected=403,json={})
    req('POST','/api/school-hub/timetables',aw,expected=403,json={'entries':[]})
    req('GET','/api/school-hub/audit',aw,expected=403)
    # Timetable draft warnings, conflict enforcement, and explicit replacement.
    entry={'class_id':ca,'teacher_id':t1['id'],'subject':'Math','weekday':0,'start':'08:00','end':'09:00','room':'R1'}
    conflict_entries=[entry,{**entry,'start':'08:30','end':'09:30','room':'R2'}]
    bad=js('POST','/api/school-hub/timetables',a,json={'name':'Bad draft','entries':conflict_entries})
    assert bad['conflicts']
    req('POST',f"/api/school-hub/timetables/{bad['id']}/publish",a,expected=409,json={})
    tt1=js('POST','/api/school-hub/timetables',a,json={'name':'Published one','entries':[entry]})
    js('POST',f"/api/school-hub/timetables/{tt1['id']}/publish",a,json={})
    tt2=js('POST','/api/school-hub/timetables',a,json={'name':'Conflicting draft','entries':[entry]})
    req('POST',f"/api/school-hub/timetables/{tt2['id']}/publish",a,expected=409,json={})
    replaced=js('POST',f"/api/school-hub/timetables/{tt2['id']}/publish",a,json={'replace_published':True})
    assert replaced['replaced_timetable_ids']==[tt1['id']]
    # Custom timetable manager sees drafts/history but cannot change settings.
    ct=login('alpha','customtime')['token']
    custom_tt=js('POST','/api/school-hub/timetables',ct,json={'name':'Custom draft','entries':[]})
    assert any(x['id']==custom_tt['id'] for x in bootstrap(ct)['timetables'])
    req('PUT','/api/school-hub/settings',ct,expected=403,json={})
    req('GET','/api/school-hub/audit',ct,expected=403)
    # Withdrawal retains the historical publication timestamp.
    js('POST',f"/api/school-hub/timetables/{tt2['id']}/unpublish",a,json={})
    with core.db() as c:
        old=c.execute('SELECT status,published_at FROM sh_timetables WHERE id=?',(tt2['id'],)).fetchone()
        assert old['status']=='unpublished' and old['published_at']
    # Republish a draft, then substitution must preserve the published snapshot.
    tt3=js('POST','/api/school-hub/timetables',a,json={'name':'Current schedule','entries':[entry]})
    js('POST',f"/api/school-hub/timetables/{tt3['id']}/publish",a,json={})
    current_before=bootstrap(a)['timetable']
    original_entry=next(x for x in current_before['entries'] if x['class_id']==ca)
    revision=js('POST',f"/api/school-hub/timetables/{tt3['id']}/entries/{original_entry['id']}/substitute",a,json={'new_teacher_id':t2['id'],'reason':'Cover lesson'})
    assert revision['status']=='draft' and revision['draft_id']
    current_after=bootstrap(a)['timetable']
    assert next(x for x in current_after['entries'] if x['class_id']==ca)['teacher_id']==t1['id']
    draft=next(x for x in bootstrap(a)['timetables'] if x['id']==revision['draft_id'])
    assert next(x for x in draft['entries'] if x['class_id']==ca)['teacher_id']==t2['id']
    js('POST',f"/api/school-hub/timetables/{revision['draft_id']}/publish",a,json={'replace_published':True})
    # Cross-school timetable/class access is rejected.
    req('POST',f"/api/school-hub/timetables/{tt3['id']}/publish",b,expected=404,json={})
    req('POST','/api/school-hub/timetables',b,expected=404,json={'entries':[entry]})
    # Assignments, late submission, versions, protected files, and grade audit.
    tokens={}
    for username in ['teacher1','student1','student2','parent1','parent2','customplain','customgrades','customreports']:
        tokens[username]=login('alpha',username)['token']
    at=tokens['teacher1']; ast1=tokens['student1']; ast2=tokens['student2']; ap1=tokens['parent1']; ap2=tokens['parent2']
    assignment=js('POST','/api/school-hub/assignments',at,json={'class_id':ca,'title':'Past work','due_date':'2000-01-01','max_points':100})
    aid=assignment['id']
    sub=js('POST','/api/school-hub/submissions',ast1,json={'assignment_id':aid,'content':'first'})
    sid=sub['id']; assert sub['late'] is True
    req('GET',f'/api/school-hub/submissions/{sid}/versions',ast2,expected=403)
    req('GET',f'/api/school-hub/submissions/{sid}/versions',ap2,expected=403)
    req('GET',f'/api/school-hub/submissions/{sid}/versions',b,expected=404)
    file64=base64.b64encode(b'second version').decode()
    js('POST','/api/school-hub/submissions',ast1,json={'assignment_id':aid,'content':'second','file_name':'work.txt','file_base64':file64,'content_type':'text/plain'})
    versions=js('GET',f'/api/school-hub/submissions/{sid}/versions',ast1)
    assert len(versions)==2 and [v['content'] for v in versions]==['first','second'], versions
    req('GET',f'/api/school-hub/submissions/{sid}/versions/1/file',ast1,expected=404)
    req('GET',f'/api/school-hub/submissions/{sid}/versions/2/file',ast1,expected=200)
    req('GET',f'/api/school-hub/submissions/{sid}/versions/2/file',ast2,expected=403)
    req('GET',f'/api/school-hub/submissions/{sid}/file',ap1,expected=200)
    req('GET',f'/api/school-hub/submissions/{sid}/file',ap2,expected=403)
    js('PUT',f'/api/school-hub/submissions/{sid}',at,json={'grade':80,'feedback':'good','reason':'first review'})
    js('PUT',f'/api/school-hub/submissions/{sid}',tokens['customgrades'],json={'grade':85,'feedback':'reviewed','reason':'second review'})
    events=js('GET',f'/api/school-hub/submissions/{sid}/grades',ap1)
    assert len(events)==2 and events[-1]['new_grade']==85
    req('PUT',f'/api/school-hub/submissions/{sid}',tokens['customplain'],expected=403,json={'grade':90})
    js('POST','/api/school-hub/submissions',ast1,json={'assignment_id':aid,'content':'third'})
    assert len(js('GET',f'/api/school-hub/submissions/{sid}/versions',ast1))==3
    assert len(js('GET',f'/api/school-hub/submissions/{sid}/grades',ast1))==2
    future=js('POST','/api/school-hub/assignments',at,json={'class_id':ca,'title':'Future work','due_date':'2999-01-01'})
    assert js('POST','/api/school-hub/submissions',ast1,json={'assignment_id':future['id'],'content':'future'})['late'] is False
    req('PUT',f'/api/school-hub/assignments/{future["id"]}',at,expected=400,json={'due_date':'not-a-date'})
    req('PUT',f'/api/school-hub/assignments/{future["id"]}',at,expected=400,json={'max_points':-2})
    # Exam approval visibility and audited edits.
    exam=js('POST','/api/school-hub/exams',a,json={'class_id':ca,'title':'Math exam','subject':'Math','exam_date':'2026-12-01','academic_year':'2026','max_marks':100})
    eid=exam['id']
    js('PUT',f'/api/school-hub/exams/{eid}/results/{s1["id"]}',at,json={'marks':90})
    js('PUT',f'/api/school-hub/exams/{eid}/results/{s2["id"]}',at,json={'marks':70})
    assert not bootstrap(ast1)['exam_results']
    js('POST',f'/api/school-hub/exams/{eid}/results/{s1["id"]}/approve',at,json={})
    result=next(x for x in bootstrap(ast1)['exam_results'] if x['student_id']==s1['id'])
    assert result['grade']=='A' and result['approved']==1
    assert any(x['student_id']==s1['id'] for x in bootstrap(ap1)['exam_results'])
    assert not bootstrap(ap2)['exam_results']
    req('PUT',f'/api/school-hub/exams/{eid}/results/{s1["id"]}',at,expected=400,json={'marks':91})
    js('PUT',f'/api/school-hub/exams/{eid}/results/{s1["id"]}',at,json={'marks':91,'reason':'Correction approved by review'})
    assert not bootstrap(ast1)['exam_results']
    js('POST',f'/api/school-hub/exams/{eid}/results/{s1["id"]}/approve',at,json={})
    # Report cards are drafts until published and remain snapshots after edits.
    card=js('POST',f'/api/school-hub/students/{s1["id"]}/report-cards',at,json={'academic_year':'2026'})
    cid=card['id']
    req('GET',f'/api/school-hub/report-cards/{cid}',ast1,expected=403)
    req('GET',f'/api/school-hub/report-cards/{cid}',ap1,expected=403)
    js('POST',f'/api/school-hub/report-cards/{cid}/publish',at,json={})
    published=js('GET',f'/api/school-hub/report-cards/{cid}',ap1)
    original_marks=published['entries'][0]['marks']
    js('PUT',f'/api/school-hub/exams/{eid}/results/{s1["id"]}',at,json={'marks':95,'reason':'Post-publication correction'})
    js('POST',f'/api/school-hub/exams/{eid}/results/{s1["id"]}/approve',at,json={})
    assert js('GET',f'/api/school-hub/report-cards/{cid}',ap1)['entries'][0]['marks']==original_marks
    req('POST',f'/api/school-hub/report-cards/{cid}/publish',tokens['customplain'],expected=403,json={})
    # Finance access is linked-child scoped; no provider call is made.
    invoice=js('POST','/api/school-hub/finance/invoices',a,json={'student_id':s1['id'],'description':'Term fee','amount':100,'due_date':'2026-12-31'})
    iid=invoice['id']
    assert [x['id'] for x in js('GET','/api/school-hub/finance/overview',ap1)['invoices']]==[iid]
    assert js('GET','/api/school-hub/finance/overview',ap2)['invoices']==[]
    req('GET',f'/api/school-hub/finance/invoices/{iid}',b,expected=404)
    # Unlinking immediately removes all child records from the parent bootstrap.
    js('DELETE',f"/api/school-hub/parents/{p1['id']}/links/{s1['id']}",a)
    parent_data=bootstrap(ap1)
    assert parent_data['students']==[] and parent_data['attendance']==[] and parent_data['submissions']==[] and parent_data['report_cards']==[] and parent_data['parent_links']==[]
    req('GET',f'/api/school-hub/students/{s1["id"]}/academic-history',ap1,expected=403)
    req('GET',f'/api/school-hub/report-cards/{cid}',ap1,expected=404)
    assert js('GET','/api/school-hub/finance/overview',ap1)['invoices']==[]
    # Role changes and deactivation revoke every existing session.
    teacher_login=login('alpha','teacher1')['token']
    teacher_login2=login('alpha','teacher1')['token']
    js('PUT',f'/api/school-hub/users/{t1["id"]}',a,json={'active':False})
    req('GET','/api/school-hub/bootstrap',teacher_login,expected=401)
    req('GET','/api/school-hub/bootstrap',teacher_login2,expected=401)
    req('POST','/api/school-hub/login',expected=401,json={'school_slug':'alpha','username':'teacher1','password':'password123'})
    js('PUT',f'/api/school-hub/users/{t1["id"]}',a,json={'active':True})
    # Password change keeps only the current session; recovery links are single-use and newest-only.
    current=login('alpha','teacher1')['token']; other=login('alpha','teacher1')['token']
    js('POST','/api/school-hub/password',current,json={'current_password':'password123','new_password':'newpassword123'})
    req('GET','/api/school-hub/bootstrap',other,expected=401)
    req('GET','/api/school-hub/bootstrap',current,expected=200)
    req('POST','/api/school-hub/login',expected=401,json={'school_slug':'alpha','username':'teacher1','password':'password123'})
    new_token=login('alpha','teacher1','newpassword123')['token']
    link1=js('POST',f'/api/school-hub/users/{t1["id"]}/recovery-link',a)['recovery_url']
    link2=js('POST',f'/api/school-hub/users/{t1["id"]}/recovery-link',a)['recovery_url']
    raw1=re.search(r'recover=([^&]+)',link1).group(1); raw2=re.search(r'recover=([^&]+)',link2).group(1)
    req('POST','/api/school-hub/password-recovery/reset',expected=400,json={'token':raw1,'new_password':'resetpassword123'})
    js('POST','/api/school-hub/password-recovery/reset',json={'token':raw2,'new_password':'resetpassword123'})
    req('GET','/api/school-hub/bootstrap',new_token,expected=401)
    req('POST','/api/school-hub/password-recovery/reset',expected=400,json={'token':raw2,'new_password':'anotherpassword123'})
    # Isolated shell routes remain available.
    for path in ['/school-hub','/school-hub-sw.js','/school-hub-manifest.webmanifest']:
        req('GET',path)
print(f'PASS: {checks} ASGI checks; temporary data: {root}')
