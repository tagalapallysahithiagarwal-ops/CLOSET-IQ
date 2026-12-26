import { ArrowRight, LockKeyhole, ShieldCheck, Sparkles, UserRound } from 'lucide-react'

type Account = { authenticated:boolean; user?:{id:number;email:string;display_name:string}|null }
type WardrobeItem = { is_demo:boolean }

export default function AccountPage({account,items,tryStatus,apiHealth,onSignIn,onSignOut,onGoCloset,onGoTryOn}:{
  account:Account|null
  items:WardrobeItem[]
  tryStatus:any
  apiHealth:any
  onSignIn:()=>void
  onSignOut:()=>void
  onGoCloset:()=>void
  onGoTryOn:()=>void
}) {
  const signedIn=!!account?.authenticated
  const personalCount=items.filter(item=>!item.is_demo).length
  return <>
    <div className="page-heading"><div><div className="eyebrow">ACCOUNT AND PRIVACY</div><h1>Profile &amp; settings</h1><p>Manage your private wardrobe session and see which services are ready.</p></div></div>
    <div className="account-settings-grid">
      <section className="panel account-profile-panel"><div className="account-profile-icon"><UserRound size={22}/></div><div className="eyebrow">PROFILE</div><h2>{signedIn?account?.user?.display_name:'Demo mode'}</h2><p>{signedIn?account?.user?.email:'Sign in to create a private wardrobe. The 15 sample pieces remain available without an account.'}</p><div className="account-count"><b>{personalCount}</b><span>private wardrobe pieces</span></div>{signedIn?<button className="secondary-button" onClick={onSignOut}>Sign out</button>:<button className="primary-button" onClick={onSignIn}>Sign in or create account <ArrowRight size={14}/></button>}</section>
      <section className="panel account-security-panel"><div className="eyebrow">DATA HANDLING</div><h3>Your images stay behind your account</h3><div className="account-security-row"><ShieldCheck size={17}/><span>Passwords use salted scrypt hashes. The browser receives only an HTTP-only session cookie.</span></div><div className="account-security-row"><LockKeyhole size={17}/><span>Personal wardrobe rows and image routes are checked against the signed-in user. Demo records are read-only.</span></div><div className="account-security-row"><Sparkles size={17}/><span>Try-on person photos are sent after consent and are not stored locally by CLOSET IQ.</span></div><div className="account-quick-links"><button className="text-action" onClick={onGoCloset}>Manage wardrobe <ArrowRight size={14}/></button><button className="text-action" onClick={onGoTryOn}>Try-on settings <ArrowRight size={14}/></button></div></section>
      <section className="panel account-service-panel"><div className="eyebrow">EXTERNAL SERVICE STATUS</div><h3>Optional integrations</h3><div className="service-status-row"><span><i className={tryStatus?.configured?'service-on':'service-off'}/><b>Clothsy AI</b></span><small>{tryStatus?.message||'Checking connection…'}</small></div><div className="service-status-row"><span><i className={apiHealth?.features?.clip_model_loaded?'service-on':'service-off'}/><b>CLIP image model</b></span><small>{apiHealth?.features?.clip_model_loaded?'Model weights are loaded for local image inference.':apiHealth?.features?.clip_runtime_installed?'Runtime installed; weights load when image analysis runs.':'This workspace uses metadata fallback because the optional runtime is not installed.'}</small></div><div className="service-status-row"><span><i className={apiHealth?.features?.llm_configured?'service-on':'service-off'}/><b>Optional LLM</b></span><small>{apiHealth?.features?.llm_configured?'Backend key configured; Ask Your Closet can use LLM-assisted phrasing.':'Ask Your Closet uses deterministic answers until a backend API key is configured.'}</small></div></section>
    </div>
  </>
}
