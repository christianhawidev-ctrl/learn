import os,tempfile,sys,json
root=tempfile.mkdtemp(prefix='ll-smoke-')
os.environ['AURASCAN_DATA']=root+'/aura'
os.environ['LEARNLIVE_DATA']=root+'/ll'
os.environ['SCHOOL_HUB_RATE_LIMIT']='1000'
sys.path.insert(0,'aurascan')
from fastapi.testclient import TestClient
from app import main as core
from app import school_hub as sh
from app import learn_live_core as ll
core.init_db(); sh.init_db(); ll.init_db()
with TestClient(core.app) as c:
 def req(m,p,t=None,e=200,**kw):
  h=kw.pop('headers',{})
  if t:h['Authorization']='Bearer '+t
  r=c.request(m,p,headers=h,**kw)
  if r.status_code!=e: raise AssertionError(f'{m} {p} {r.status_code} {r.text[:1500]}')
  return r
 def js(*a,**kw):return req(*a,**kw).json()
 d=js('POST','/api/school-hub/register-school',json={'name':'Alpha','admin_name':'Admin','username':'admin','password':'password123','slug':'alpha'})
 a=d['token']; print('registered',d['school'])
 cl=js('POST','/api/school-hub/classes',a,json={'name':'A'})['id']
 t=js('POST','/api/school-hub/users',a,json={'full_name':'Teacher','username':'teacher','password':'password123','role':'teacher','class_id':cl})['user']
 s=js('POST','/api/school-hub/users',a,json={'full_name':'Student','username':'student','password':'password123','role':'student','class_id':cl})['user']
 at=js('POST','/api/school-hub/login',json={'school_slug':'alpha','username':'teacher','password':'password123'})['token']
 ast=js('POST','/api/school-hub/login',json={'school_slug':'alpha','username':'student','password':'password123'})['token']
 print('structures',js('GET','/api/learn-live/brain/structures')['model_available'])
 print('admin config',js('GET','/api/learn-live/admin/config',a)['school'])
 js('POST','/api/learn-live/admin/subjects',a,json={'name':'Biology'})
 # approve admin and teacher through API
 admin_id='school-hub:'+str(d['user']['id'])
 js('PATCH','/api/learn-live/admin/access/'+admin_id,a,json={'approved':True,'role':'school_admin'})
 js('GET','/api/learn-live/documents',at)
 teacher_id='school-hub:'+str(t['id'])
 js('PATCH','/api/learn-live/admin/access/'+teacher_id,a,json={'approved':True,'role':'teacher','class_ids':[cl]})
 js('GET','/api/learn-live/documents',ast)
 student_id='school-hub:'+str(s['id'])
 js('PATCH','/api/learn-live/admin/access/'+student_id,a,json={'approved':True,'role':'student','class_ids':[cl]})
 up=js('POST','/api/learn-live/documents',at,e=201,data={'area':'library','subject':'Biology','class_ids':str(cl)},files={'file':('cells.txt',b'Photosynthesis is the process cells use to convert light energy into chemical energy.','text/plain')})
 did=up['document']['id']; print('uploaded',up)
 js('POST',f'/api/learn-live/documents/{did}/review',a,json={'decision':'APPROVED_CLASS','class_ids':[cl],'subject':'Biology'})
 knowledge=js('POST','/api/learn-live/ai/chat',at,json={'question':'Explain photosynthesis','subject':'Biology'})
 print('chat fallback',knowledge['status'])
 assert knowledge['status']=='LOCAL_KNOWLEDGE_MODE' and knowledge['sources']
 print('outside',js('POST','/api/learn-live/ai/chat',at,e=400,json={'question':'Tell me a joke'}))
 print('progress',js('POST','/api/learn-live/brain/progress',ast,json={'structure_id':'hippocampus','activity_type':'quiz','answer_index':0}))
 print('all good',root)
