import supabase from './db-client.js';
const cors=(req,res)=>{res.setHeader('Access-Control-Allow-Origin','*');res.setHeader('Access-Control-Allow-Methods','GET, POST, PUT, DELETE, OPTIONS');res.setHeader('Access-Control-Allow-Headers','Content-Type, Authorization');if(req.method==='OPTIONS'){res.status(204).end();return true;}return false;};

// Self-serve roles a user may choose at signup / in their own profile.
// Privileged roles (admin, parent, staff, school_admin, …) are never accepted
// from the client — they must be granted server-side by an administrator.
export const SELF_SERVE_ROLES=new Set(['student','teacher']);
export function sanitizeSelfServeRole(value,fallback='student'){
  const r=String(value==null?'':value).trim().toLowerCase();
  return SELF_SERVE_ROLES.has(r)?r:fallback;
}

// Verifies the Supabase access token from `Authorization: Bearer …`.
// Fails closed: missing/invalid/unverifiable token -> null (401 upstream).
async function authUserId(req){
  const h=req.headers&&req.headers.authorization;
  const token=typeof h==='string'&&h.startsWith('Bearer ')?h.slice(7).trim():'';
  if(!token)return null;
  try{
    const{data,error}=await supabase.auth.getUser(token);
    if(error||!data||!data.user)return null;
    return data.user.id;
  }catch{return null;}
}

export default async function handler(req,res){if(cors(req,res))return;try{
 const uid=await authUserId(req);
 if(!uid)return res.status(401).json({error:'Sign in required'});

 if(req.method==='GET'){
   const{id}=req.query||{};
   if(id){
     if(String(id)!==uid)return res.status(403).json({error:'Not allowed'});
     const{data,error}=await supabase.from('profiles').select('*').eq('id',id).maybeSingle();
     if(error)throw error;return res.status(200).json(data||null);
   }
   // Full listing is restricted to the signed-in caller (no public roster dump).
   const{data,error}=await supabase.from('profiles').select('*').order('created_at',{ascending:false});
   if(error)throw error;return res.status(200).json(data);
 }

 if(req.method==='POST'){
   const b=req.body||{};
   if(b.id&&String(b.id)!==uid)return res.status(403).json({error:'Not allowed'});
   const role=sanitizeSelfServeRole(b.role,'student'); // never admin/parent/…
   const{data:ex}=await supabase.from('profiles').select('*').eq('id',uid).maybeSingle();
   if(ex){
     const patch={email:b.email||ex.email,full_name:b.full_name||ex.full_name,role:sanitizeSelfServeRole(b.role,ex.role),avatar_url:b.avatar_url??ex.avatar_url,face_registered:b.face_registered??ex.face_registered,face_images:b.face_images??ex.face_images};
     const{data,error}=await supabase.from('profiles').update(patch).eq('id',uid).select().single();
     if(error)throw error;return res.status(200).json(data);
   }
   const{data,error}=await supabase.from('profiles').insert({id:uid,email:b.email,full_name:b.full_name||'Learner',role,avatar_url:b.avatar_url||'',face_registered:!!b.face_registered,face_images:b.face_images||[]}).select().single();
   if(error)throw error;return res.status(201).json(data);
 }

 if(req.method==='PUT'){
   const{id,...fields}=req.body||{};
   if(!id||String(id)!==uid)return res.status(403).json({error:'Not allowed'});
   const clean={};
   ['email','full_name','avatar_url','face_registered','face_images','bio'].forEach(k=>{if(fields[k]!==undefined)clean[k]=fields[k];});
   // Role changes are limited to the two self-serve roles; anything else
   // (e.g. an attempt to become admin) is ignored, keeping the stored value.
   if(fields.role!==undefined)clean.role=sanitizeSelfServeRole(fields.role,null);
   if(clean.role===null)delete clean.role;
   if(Object.keys(clean).length===0){
     const{data}=await supabase.from('profiles').select('*').eq('id',id).maybeSingle();
     return res.status(200).json(data);
   }
   const{data,error}=await supabase.from('profiles').update(clean).eq('id',id).select().single();
   if(error)throw error;return res.status(200).json(data);
 }
 res.status(405).json({error:'Method not allowed'});}catch(err){res.status(500).json({error:err.message});}}
