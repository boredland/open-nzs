// Reads an RData file with one data frame from stdin and writes every column as a text file, one value per line; NA is \N, names are in "meta".
// For files too large for R or pandas in memory:  cc -O2 -o rdata_columns tools/rdata_columns.c; xz -dc OK.RData | ./rdata_columns FOLDER
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
static unsigned char b[1<<22]; static size_t p=0,n=0; static FILE*in; static const char*dir;
static void rd(void*o,size_t k){char*q=o;while(k){if(p==n){n=fread(b,1,sizeof b,in);p=0;if(!n){fprintf(stderr,"early end\n");exit(2);}}size_t m=n-p<k?n-p:k;if(q){memcpy(q,b+p,m);q+=m;}p+=m;k-=m;}}
static int32_t i4(){uint32_t x;rd(&x,4);return (int32_t)__builtin_bswap32(x);}
static double d8(){uint64_t x;rd(&x,8);x=__builtin_bswap64(x);double d;memcpy(&d,&x,8);return d;}
static int64_t len(){int32_t l=i4();if(l==-1){int64_t h=i4();return (h<<32)|(uint32_t)i4();}return l;}
static char*ref[100000];static int nref=1;static int dep=0,col=0;static FILE*meta;
static char last[1<<20];
static void item(int depth,const char*tag,int incol);
static void attrs(int depth){item(depth+1,"attr",0);}
static void str(FILE*o){int f=i4();int t=f&255;if(t!=9){fprintf(stderr,"not a string %d\n",t);exit(3);}int l=i4();if(l==-1){strcpy(last,"\\N");}else{rd(last,l);last[l]=0;for(int i=0;i<l;i++)if(last[i]=='\n'||last[i]=='\r')last[i]=' ';}if(o){fputs(last,o);fputc('\n',o);}}
static void item(int depth,const char*tag,int incol){
 int f=i4();int t=f&255,at=(f>>9)&1,tg=(f>>10)&1;FILE*o=0;
 if(t==2||t==6){ // pairlist
  for(;;){char name[256]="";if(at)attrs(depth);if(tg){int g=i4();int gt=g&255;if(gt==1){str(0);ref[nref++]=strdup(last);snprintf(name,256,"%s",last);}else if(gt==255){int r=g>>8;if(!r)r=i4();snprintf(name,256,"%s",ref[r]);}}
   fprintf(meta,"%*stag %s\n",depth,"",name);item(depth+1,name,0);
   f=i4();t=f&255;at=(f>>9)&1;tg=(f>>10)&1;if(t==254)return;if(t!=2){fprintf(stderr,"pairlist end %d\n",t);exit(4);}}}
 if(t==254||t==242||t==253||t==251)return;
 if(t==1){str(0);ref[nref++]=strdup(last);return;} if(t==255){if(!(f>>8))i4();return;}
 if(t==238){ // ALTREP
  item(depth+1,"",0);item(depth+1,"",0);item(depth+1,"",0);fprintf(meta,"ALTREP at column %d\n",col);return;}
 if(t==22){ref[nref++]=strdup("ptr");item(depth+1,"",0);item(depth+1,"",0);if(at)attrs(depth);return;}
 int64_t l=len();
 if(incol){char fn[512];snprintf(fn,512,"%s/%03d.txt",dir,col);o=fopen(fn,"w");setvbuf(o,0,_IOFBF,1<<20);fprintf(meta,"column %d type %d length %ld\n",col,t,(long)l);}
 else if(l<100000&&(t==16)&&strcmp(tag,"row.names")){fprintf(meta,"%*s%s:",depth,"",tag);for(int64_t i=0;i<l;i++){str(0);fprintf(meta," %s |",last);}fputc('\n',meta);if(at)attrs(depth);return;}
 if(t==16)for(int64_t i=0;i<l;i++)str(o);
 else if(t==10||t==13)for(int64_t i=0;i<l;i++){int v=i4();if(o){if(v==INT32_MIN)fputs("\\N\n",o);else fprintf(o,"%d\n",v);}}
 else if(t==14)for(int64_t i=0;i<l;i++){double v=d8();if(o){if(isnan(v))fputs("\\N\n",o);else fprintf(o,"%.15g\n",v);}}
 else if(t==19)for(int64_t i=0;i<l;i++){if(depth<=2){col=i+1;item(depth+1,"",1);}else item(depth+1,"",0);}
 else{fprintf(stderr,"type %d\n",t);exit(5);}
 if(o)fclose(o); if(at)attrs(depth);}
int main(int c,char**v){in=stdin;dir=v[1];char m[512];snprintf(m,512,"%s/meta",dir);meta=fopen(m,"w");char h[5];rd(h,5);if(memcmp(h,"RDX",3)){fprintf(stderr,"magic %.5s\n",h);return 1;}char z[2];rd(z,2);int ver=i4();i4();i4();if(ver==3){int l=i4();rd(0,l);}item(0,"",0);fclose(meta);return 0;}
