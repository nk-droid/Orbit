const round=n=>Math.round(n*100)/100
const inside=(p,r)=>p[0]>r.x+.01&&p[0]<r.x+r.width-.01&&p[1]>r.y+.01&&p[1]<r.y+r.height-.01
export function intersects(a,b,r,pad=0) {
  const left=r.x-pad,right=r.x+r.width+pad,top=r.y-pad,bottom=r.y+r.height+pad
  if(Math.abs(a[0]-b[0])<.02)return a[0]>left+.01&&a[0]<right-.01&&Math.max(a[1],b[1])>top+.01&&Math.min(a[1],b[1])<bottom-.01
  return a[1]>top+.01&&a[1]<bottom-.01&&Math.max(a[0],b[0])>left+.01&&Math.min(a[0],b[0])<right-.01
}
class Heap {
  values=[]
  push(value) {
    let i=this.values.length;this.values.push(value)
    while(i){const p=(i-1)>>1;if(this.values[p].priority<=value.priority)break;this.values[i]=this.values[p];i=p}
    this.values[i]=value
  }
  pop() {
    const first=this.values[0],last=this.values.pop()
    if(this.values.length) {
      let i=0
      while(i*2+1<this.values.length) {
        let child=i*2+1
        if(child+1<this.values.length&&this.values[child+1].priority<this.values[child].priority)child++
        if(this.values[child].priority>=last.priority)break
        this.values[i]=this.values[child];i=child
      }
      this.values[i]=last
    }
    return first
  }
}
function ports(r) {
  const x=r.x,y=r.y,w=r.width,h=r.height,d=24
  return [
    {point:[x+w/2,y],escape:[x+w/2,y-d],direction:3},
    {point:[x+w,y+h/2],escape:[x+w+d,y+h/2],direction:0},
    {point:[x+w/2,y+h],escape:[x+w/2,y+h+d],direction:1},
    {point:[x,y+h/2],escape:[x-d,y+h/2],direction:2},
  ].map(p=>({...p,point:p.point.map(round),escape:p.escape.map(round)}))
}
export function createRouter(nodes,headers,width,height) {
  // Original source and target cards retain their endpoints around these obstacles.
  const blockers=[...nodes.map(n=>({x:n.x-6,y:n.y-6,width:n.width+12,height:n.height+12})),...headers]
  const allPorts=new Map(nodes.map(n=>[n.id,ports(n)]))
  const xs=new Set([-32,-16,0,width+16,width+32]),ys=new Set([-16,0,height+16,height+32])
  for(const r of blockers) {
    for(const x of [r.x-18,r.x+r.width+18])xs.add(round(x))
    for(const y of [r.y-18,r.y+r.height+18])ys.add(round(y))
  }
  for(const list of allPorts.values())for(const p of list){xs.add(p.escape[0]);ys.add(p.escape[1])}
  const X=[...xs].sort((a,b)=>a-b),Y=[...ys].sort((a,b)=>a-b),nx=X.length
  const point=id=>[X[id%nx],Y[Math.floor(id/nx)]]
  const gridId=p=>Y.indexOf(p[1])*nx+X.indexOf(p[0])
  const adjacency=new Map(),usage=new Map()
  function neighbors(id) {
    if(adjacency.has(id))return adjacency.get(id)
    const x=id%nx,y=Math.floor(id/nx),a=point(id),result=[]
    for(const [xx,yy,d] of [[x+1,y,0],[x,y+1,1],[x-1,y,2],[x,y-1,3]]) {
      if(xx<0||xx>=nx||yy<0||yy>=Y.length)continue
      const other=yy*nx+xx,b=point(other)
      if(blockers.some(r=>intersects(a,b,r)))continue
      result.push({id:other,direction:d,length:Math.abs(a[0]-b[0])+Math.abs(a[1]-b[1])})
    }
    adjacency.set(id,result)
    return result
  }
  return (from,to)=>{
    const sources=allPorts.get(from).filter(p=>!blockers.some(r=>inside(p.escape,r)))
    const targets=allPorts.get(to).filter(p=>!blockers.some(r=>inside(p.escape,r)))
    if(!sources.length||!targets.length)throw new Error('No clear connector port for '+from+' to '+to)
    const targetMap=new Map(targets.map(p=>[gridId(p.escape),p]))
    const heuristic=id=>Math.min(...targets.map(t=>{const p=point(id);return Math.abs(p[0]-t.escape[0])+Math.abs(p[1]-t.escape[1])}))
    const queue=new Heap(),distance=new Map(),previous=new Map(),starts=new Map()
    for(const s of sources) {
      const key=gridId(s.escape)*4+s.direction
      distance.set(key,0);starts.set(key,s)
      queue.push({key,cost:0,priority:heuristic(gridId(s.escape))})
    }
    let finish
    while(queue.values.length) {
      const current=queue.pop()
      if(current.cost!==distance.get(current.key))continue
      const id=Math.floor(current.key/4),direction=current.key%4
      if(targetMap.has(id)){finish=current.key;break}
      for(const next of neighbors(id)) {
        const key=next.id*4+next.direction,edge=[Math.min(id,next.id),Math.max(id,next.id)].join(':')
        const cost=current.cost+next.length+(direction===next.direction?0:24)+(usage.get(edge)||0)*10
        if(cost>=(distance.get(key)??Infinity))continue
        distance.set(key,cost);previous.set(key,current.key)
        queue.push({key,cost,priority:cost+heuristic(next.id)})
      }
    }
    if(finish===undefined)throw new Error('No clear connector route for '+from+' to '+to)
    const ids=[];let key=finish
    while(key!==undefined){ids.push(Math.floor(key/4));if(!previous.has(key))break;key=previous.get(key)}
    ids.reverse()
    for(let i=1;i<ids.length;i++) {
      const edge=[Math.min(ids[i-1],ids[i]),Math.max(ids[i-1],ids[i])].join(':')
      usage.set(edge,(usage.get(edge)||0)+1)
    }
    const source=starts.get(key),target=targetMap.get(Math.floor(finish/4))
    const all=[source.point,...ids.map(point),target.point],result=[]
    for(const p of all) {
      if(result.length&&p[0]===result.at(-1)[0]&&p[1]===result.at(-1)[1])continue
      if(result.length>=2) {
        const a=result.at(-2),b=result.at(-1)
        if((a[0]===b[0]&&b[0]===p[0])||(a[1]===b[1]&&b[1]===p[1]))result.pop()
      }
      result.push(p)
    }
    return result
  }
}
