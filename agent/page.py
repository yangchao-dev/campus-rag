"""前端单页：登录/注册 + 问答 + 知识库维护，全部内联，无外部依赖。

拆成独立文件的原因：原来塞在 unified_app.py 里，1000 多行的 Python 里
夹着 500 行 HTML，改一处前端要在 Python 里翻半天。这里只有 PAGE 一个变量。

改页面不用重启也行——但要改 Python 逻辑就必须重启进程。
"""

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CampusAgent · 校园智能助手</title>
<style>
  :root{
    --ink:#17212b; --ink-2:#4a5867; --ink-3:#7b8794;
    --line:#e3e8ef; --bg:#f6f8fb; --card:#fff;
    --brand:#1f3a5f; --brand-2:#2f6fb0; --accent:#e8f0fa;
    --danger:#c0392b; --ok:#1f6b41;
    --radius:14px;
  }
  *{box-sizing:border-box;}
  html,body{height:100%;}
  body{
    margin:0;background:var(--bg);color:var(--ink);
    font-family:"PingFang SC","Microsoft YaHei","Segoe UI",system-ui,sans-serif;
    -webkit-font-smoothing:antialiased;
  }
  button{font-family:inherit;}

  /* ---------------- 登录 / 注册 ---------------- */
  #gate{
    position:fixed;inset:0;z-index:60;display:flex;align-items:center;justify-content:center;
    padding:20px;background:linear-gradient(150deg,#1b3455,#28496f 45%,#35618f);
  }
  .gate-card{
    width:100%;max-width:392px;background:#fff;border-radius:18px;padding:26px 26px 20px;
    box-shadow:0 24px 60px -28px rgba(10,25,45,.85);
  }
  .gate-brand{display:flex;align-items:center;gap:11px;margin-bottom:20px;}
  .gate-logo{
    width:40px;height:40px;border-radius:12px;background:var(--brand);color:#fff;
    display:grid;place-items:center;font-weight:700;font-size:14px;letter-spacing:.5px;
  }
  .gate-brand h2{margin:0;font-size:16.5px;font-weight:600;}
  .gate-brand p{margin:3px 0 0;font-size:12px;color:var(--ink-3);}
  .tabs{display:flex;gap:6px;background:#f1f4f8;padding:4px;border-radius:10px;margin-bottom:16px;}
  .tabs button{
    flex:1;border:0;background:transparent;padding:8px 0;border-radius:8px;
    font-size:13.5px;color:var(--ink-2);cursor:pointer;
  }
  .tabs button.on{background:#fff;color:var(--brand);font-weight:600;
                  box-shadow:0 1px 4px -2px rgba(23,33,43,.35);}
  .field{margin-bottom:12px;}
  .field label{display:block;font-size:12.5px;color:var(--ink-2);margin-bottom:5px;}
  .field input{
    width:100%;border:1px solid var(--line);border-radius:10px;padding:10px 12px;
    font-size:14px;outline:none;font-family:inherit;background:#fbfcfe;
  }
  .field input:focus{border-color:var(--brand-2);background:#fff;
                     box-shadow:0 0 0 3px rgba(47,111,176,.12);}
  .submit{
    width:100%;border:0;background:var(--brand);color:#fff;padding:11px 0;border-radius:11px;
    font-size:14.5px;cursor:pointer;margin-top:4px;
  }
  .submit:hover{background:#182f4d;}
  .submit:disabled{background:#b9c4d2;cursor:not-allowed;}
  .gate-msg{min-height:18px;font-size:12.5px;margin:10px 2px 0;line-height:1.5;}
  .gate-msg.bad{color:var(--danger);}
  .gate-msg.good{color:var(--ok);}
  .gate-hint{margin-top:14px;font-size:11.8px;color:var(--ink-3);line-height:1.7;
             border-top:1px dashed var(--line);padding-top:12px;}
  .gate-hint b{color:var(--ink-2);font-weight:600;}

  /* ---------------- 主界面 ---------------- */
  .app{display:flex;flex-direction:column;height:100vh;max-width:980px;margin:0 auto;}

  header.top{
    display:flex;align-items:center;justify-content:space-between;
    padding:12px 20px;background:var(--brand);color:#fff;flex:0 0 auto;gap:12px;
  }
  .brand{display:flex;align-items:center;gap:12px;min-width:0;}
  .logo{
    width:38px;height:38px;border-radius:11px;background:rgba(255,255,255,.14);
    display:grid;place-items:center;font-weight:700;font-size:14px;letter-spacing:.5px;
    border:1px solid rgba(255,255,255,.18);flex:0 0 auto;
  }
  .brand h1{margin:0;font-size:16px;font-weight:600;letter-spacing:.3px;}
  .brand p{margin:2px 0 0;font-size:12px;opacity:.7;}
  .head-right{display:flex;align-items:center;gap:10px;flex-wrap:wrap;justify-content:flex-end;}
  .kb{font-size:12px;opacity:.85;display:flex;align-items:center;gap:6px;
      padding:4px 8px;border-radius:6px;}
  .kb.retry{cursor:pointer;}
  .kb.retry:hover{background:rgba(255,255,255,.1);}
  .dot{width:7px;height:7px;border-radius:50%;background:#f0b429;
       box-shadow:0 0 0 3px rgba(240,180,41,.18);animation:pulse 1.2s ease-in-out infinite;}
  .dot.ok{background:#39b06a;box-shadow:0 0 0 3px rgba(57,176,106,.2);animation:none;}
  .dot.err{background:#e05252;box-shadow:0 0 0 3px rgba(224,82,82,.2);animation:none;}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
  .ghost{
    background:rgba(255,255,255,.1);color:#fff;border:1px solid rgba(255,255,255,.22);
    padding:7px 12px;border-radius:9px;font-size:12.5px;cursor:pointer;white-space:nowrap;
  }
  .ghost:hover{background:rgba(255,255,255,.18);}
  .ghost.primary{background:rgba(255,255,255,.92);color:var(--brand);font-weight:600;
                 border-color:transparent;}
  .ghost.primary:hover{background:#fff;}
  .whoami{display:flex;align-items:center;gap:7px;font-size:12.5px;opacity:.92;}
  .avatar{width:24px;height:24px;border-radius:50%;background:rgba(255,255,255,.2);
          display:grid;place-items:center;font-size:11.5px;font-weight:600;}
  .role-tag{font-size:10.5px;padding:1px 6px;border-radius:5px;background:rgba(255,255,255,.18);}

  main{flex:1 1 auto;overflow-y:auto;padding:22px 20px 8px;scroll-behavior:smooth;}
  .hero{margin-bottom:18px;}
  .pcard{
    background:linear-gradient(135deg,#1f3a5f,#2c5585);color:#fff;border-radius:var(--radius);
    padding:18px 20px;display:flex;flex-wrap:wrap;gap:22px;align-items:center;
    box-shadow:0 10px 26px -18px rgba(31,58,95,.9);
  }
  .pcard .who{min-width:180px;}
  .pcard .who b{font-size:20px;font-weight:600;letter-spacing:.5px;}
  .pcard .who span{display:block;font-size:12.5px;opacity:.72;margin-top:3px;}
  .pstats{display:flex;gap:26px;flex-wrap:wrap;}
  .pstat{min-width:74px;}
  .pstat i{display:block;font-style:normal;font-size:11.5px;opacity:.66;margin-bottom:3px;}
  .pstat b{font-size:18px;font-weight:600;}

  .chips{display:flex;flex-wrap:wrap;gap:9px;margin-top:16px;}
  .chip{
    background:#fff;border:1px solid var(--line);color:var(--ink-2);
    padding:8px 13px;border-radius:999px;font-size:13px;cursor:pointer;transition:.15s;
  }
  .chip:hover{border-color:var(--brand-2);color:var(--brand-2);background:var(--accent);}
  .hint{font-size:12.5px;color:var(--ink-3);margin:16px 2px 0;line-height:1.7;}
  .hint.notice{color:#8a5a12;background:#fdf7ec;border-left:3px solid #e0b060;
               padding:8px 12px;border-radius:0 8px 8px 0;margin-top:14px;}

  .feats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:18px;}
  .feat{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 14px;}
  .feat b{display:block;font-size:13px;color:var(--brand);margin-bottom:5px;font-weight:600;}
  .feat span{font-size:12.3px;color:var(--ink-3);line-height:1.65;}

  .msg{display:flex;margin-bottom:16px;}
  .msg.user{justify-content:flex-end;}
  .bubble{
    background:var(--brand-2);color:#fff;padding:11px 15px;border-radius:14px 14px 4px 14px;
    max-width:78%;font-size:14.5px;line-height:1.6;white-space:pre-wrap;word-break:break-word;
  }
  .card{
    background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
    padding:16px 18px 14px;max-width:100%;width:100%;
    box-shadow:0 2px 10px -8px rgba(23,33,43,.4);
  }
  .meta{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;}
  .badge{font-size:11.5px;padding:3px 9px;border-radius:6px;font-weight:500;}
  .badge.data{background:#e9f1fb;color:#1f5c9e;}
  .badge.knowledge{background:#e9f5ee;color:#1f6b41;}
  .badge.both{background:#fdf2e3;color:#8a5a12;}
  .badge.error{background:#fdecec;color:#a83b3b;}
  .rewrite{font-size:12px;color:#8a5a12;background:#fdf7ec;padding:3px 9px;border-radius:6px;}

  .stage{display:flex;align-items:center;gap:8px;color:var(--ink-3);font-size:13px;padding:2px 0 8px;}
  .spin{width:12px;height:12px;border:2px solid #d7dee8;border-top-color:var(--brand-2);
        border-radius:50%;animation:sp .8s linear infinite;flex:0 0 auto;}
  @keyframes sp{to{transform:rotate(360deg);}}

  .answer{font-size:14.5px;line-height:1.78;color:var(--ink);word-break:break-word;}
  .answer p{margin:0 0 9px;}
  .answer h2,.answer h3,.answer h4,.answer h5{margin:14px 0 7px;font-size:15px;font-weight:600;color:var(--brand);}
  .answer ul,.answer ol{margin:4px 0 10px;padding-left:20px;}
  .answer li{margin:3px 0;}
  .answer table{border-collapse:collapse;width:100%;margin:8px 0 12px;font-size:13px;}
  .answer th,.answer td{border:1px solid var(--line);padding:6px 9px;text-align:left;}
  .answer th{background:#f4f7fb;font-weight:600;color:var(--ink-2);}
  .answer code{background:#f2f5f9;padding:1px 5px;border-radius:4px;font-size:12.5px;}
  .cite{color:var(--brand-2);font-size:11px;margin-left:1px;}
  .caret{display:inline-block;width:7px;height:15px;background:var(--brand-2);
         vertical-align:-2px;margin-left:2px;animation:bl 1s steps(1) infinite;}
  @keyframes bl{50%{opacity:0;}}

  /* ---- 结构化数据卡片：数字由前端直接渲染，不经过模型复述 ---- */
  .cards{margin:2px 0 12px;}
  .cards:empty{display:none;}
  .kcard{border:1px solid var(--line);border-radius:12px;overflow:hidden;margin-bottom:9px;background:#fff;}
  .khead{display:flex;align-items:center;justify-content:space-between;gap:8px;
         padding:8px 13px;background:#f8fafd;border-bottom:1px solid var(--line);}
  .khead b{font-size:12.5px;color:var(--ink-2);font-weight:600;}
  .khead span{font-size:11.5px;color:var(--ink-3);white-space:nowrap;}
  .kbody{padding:12px 13px;}
  .kgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(94px,1fr));gap:10px;}
  .kstat{display:flex;flex-direction:column;gap:2px;}
  .kstat .lb{font-size:11.5px;color:var(--ink-3);}
  .kstat .vl{font-size:20px;font-weight:600;color:var(--brand);line-height:1.25;
             font-variant-numeric:tabular-nums;letter-spacing:-.3px;}
  .kstat .vl i{font-size:12px;font-weight:500;color:var(--ink-3);font-style:normal;margin-left:1px;}
  .kstat .ht{font-size:11px;color:var(--ink-3);}
  .kfoot{padding:8px 13px;border-top:1px dashed var(--line);font-size:11.5px;color:var(--ink-3);}
  .ktable{width:100%;border-collapse:collapse;font-size:12.5px;}
  .ktable th{background:#f8fafd;color:var(--ink-2);font-weight:600;text-align:left;
             padding:6px 10px;border-bottom:1px solid var(--line);}
  .ktable td{padding:5px 10px;border-bottom:1px solid #f0f3f8;color:var(--ink);}
  .ktable tr.bad td{color:var(--danger);}
  .ktrend{display:flex;align-items:flex-end;gap:9px;height:98px;padding-top:4px;}
  .kbar{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;
        gap:5px;height:100%;}
  .kbar .fill{width:100%;max-width:32px;background:linear-gradient(180deg,#5b93cd,#2f6fb0);
              border-radius:5px 5px 0 0;min-height:4px;}
  .kbar.cur .fill{background:linear-gradient(180deg,#e3ab4d,#c9871f);}
  .kbar .v{font-size:11px;color:var(--ink-2);font-variant-numeric:tabular-nums;}
  .klab{display:flex;gap:9px;margin-top:6px;}
  .klab span{flex:1;text-align:center;font-size:10.5px;color:var(--ink-3);white-space:nowrap;}
  .ksched{display:flex;flex-direction:column;gap:7px;}
  .kday{display:grid;grid-template-columns:42px 1fr;gap:9px;align-items:start;}
  .kday .dn{font-size:11.5px;color:var(--brand-2);font-weight:600;padding-top:6px;}
  .kslots{display:flex;flex-direction:column;gap:5px;}
  .kslot{background:#f8fafd;border-left:3px solid var(--brand-2);border-radius:0 7px 7px 0;
         padding:5px 9px;font-size:12.5px;line-height:1.5;}
  .kslot em{font-style:normal;color:var(--ink-3);font-size:11.5px;}
  .krow{display:flex;gap:10px;padding:7px 0;border-bottom:1px solid #f0f3f8;font-size:12.5px;}
  .krow:last-child{border-bottom:0;}
  .krow .t{color:var(--brand-2);white-space:nowrap;font-variant-numeric:tabular-nums;}
  .krow .d small{display:block;color:var(--ink-3);font-size:11.5px;margin-top:2px;}
  .elapsed{font-size:11.5px;color:var(--ink-3);margin-top:8px;font-variant-numeric:tabular-nums;}

  .src{margin-top:12px;padding-top:11px;border-top:1px dashed var(--line);font-size:12.5px;color:var(--ink-2);}
  .src div{margin:4px 0;}
  .src b{color:var(--brand-2);}
  details{margin-top:10px;}
  summary{cursor:pointer;font-size:12.5px;color:var(--ink-3);outline:none;}
  details pre{
    margin:9px 0 0;padding:11px;background:#f7f9fc;border:1px solid var(--line);
    border-radius:9px;font-size:11.8px;line-height:1.6;color:var(--ink-2);
    white-space:pre-wrap;max-height:280px;overflow:auto;
  }

  footer.compose{flex:0 0 auto;padding:10px 20px 18px;
                 background:linear-gradient(180deg,rgba(246,248,251,0),#f6f8fb 30%);}
  .composer{
    display:flex;gap:10px;align-items:flex-end;background:#fff;border:1px solid var(--line);
    border-radius:16px;padding:9px 10px 9px 14px;box-shadow:0 6px 20px -16px rgba(23,33,43,.6);
  }
  textarea{
    flex:1;border:0;resize:none;outline:none;font:inherit;font-size:14.5px;line-height:1.6;
    max-height:120px;padding:5px 0;color:var(--ink);background:transparent;
  }
  #send{
    border:0;background:var(--brand);color:#fff;padding:9px 18px;border-radius:11px;
    font-size:14px;cursor:pointer;flex:0 0 auto;
  }
  #send:disabled{background:#b9c4d2;cursor:not-allowed;}
  .foot-note{text-align:center;font-size:11.5px;color:var(--ink-3);margin-top:9px;}

  /* ---------------- 知识库面板 ---------------- */
  .mask{
    position:fixed;inset:0;background:rgba(12,22,36,.5);z-index:70;
    display:flex;align-items:center;justify-content:center;padding:20px;
  }
  .panel{
    width:100%;max-width:760px;max-height:86vh;background:#fff;border-radius:16px;
    display:flex;flex-direction:column;overflow:hidden;
    box-shadow:0 30px 70px -30px rgba(0,0,0,.6);
  }
  .panel-head{
    display:flex;align-items:center;justify-content:space-between;gap:12px;
    padding:15px 18px;border-bottom:1px solid var(--line);background:#f8fafd;
  }
  .panel-head h3{margin:0;font-size:15px;color:var(--brand);}
  .panel-head small{display:block;font-size:11.8px;color:var(--ink-3);margin-top:3px;font-weight:400;}
  .panel-body{padding:16px 18px;overflow:auto;flex:1 1 auto;}
  .kbstats{display:flex;gap:10px;margin-bottom:14px;flex-wrap:wrap;}
  .kstat{flex:1 1 120px;background:#f5f8fc;border:1px solid var(--line);
         border-radius:10px;padding:9px 12px;}
  .kstat i{display:block;font-style:normal;font-size:11.5px;color:var(--ink-3);margin-bottom:3px;}
  .kstat b{font-size:17px;color:var(--brand);}
  .up{display:flex;gap:10px;align-items:center;flex-wrap:wrap;
      background:#f8fafd;border:1px dashed #c8d4e2;border-radius:11px;padding:12px;}
  .up input[type=file]{flex:1 1 200px;font-size:12.5px;}
  .up button{border:0;background:var(--brand);color:#fff;padding:8px 15px;
             border-radius:9px;font-size:13px;cursor:pointer;}
  .up button:disabled{background:#b9c4d2;cursor:not-allowed;}
  .up-msg{font-size:12.3px;margin:9px 2px 0;line-height:1.6;}
  .up-msg.bad{color:var(--danger);} .up-msg.good{color:var(--ok);}
  .pwrow{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:16px;
         background:#f8fafd;border:1px dashed #c8d4e2;border-radius:11px;padding:12px;}
  .pwlabel{font-size:12.5px;color:var(--ink-3);}
  .pwrow input{flex:1 1 130px;border:1px solid var(--line);border-radius:9px;
               padding:7px 10px;font-size:12.8px;font-family:inherit;}
  .pwrow button{border:0;background:var(--brand);color:#fff;padding:8px 15px;
                border-radius:9px;font-size:13px;cursor:pointer;}
  .pwrow button:disabled{background:#b9c4d2;cursor:not-allowed;}
  .pwbox{width:100%;max-width:380px;background:#fff;border-radius:16px;padding:22px;}
  .pwbox h3{margin:0 0 4px;font-size:15.5px;color:var(--brand);}
  .pwbox small{display:block;font-size:12px;color:var(--ink-3);margin-bottom:14px;line-height:1.6;}
  .pwbox label{display:block;font-size:12px;color:var(--ink-3);margin:10px 0 5px;}
  .pwbox input{width:100%;box-sizing:border-box;border:1px solid var(--line);border-radius:9px;
               padding:9px 11px;font-size:13px;font-family:inherit;}
  .pwbox .msg{font-size:12.2px;margin-top:9px;min-height:17px;}
  .pwbox .msg.bad{color:var(--danger);} .pwbox .msg.good{color:var(--ok);}
  .pwacts{display:flex;gap:10px;margin-top:14px;}
  .pwacts button{flex:1;border:0;border-radius:9px;padding:9px;font-size:13px;cursor:pointer;}
  .pwacts .ok{background:var(--brand);color:#fff;}
  .pwacts .ok:disabled{background:#b9c4d2;cursor:not-allowed;}
  .pwacts .no{background:#eef2f7;color:#4a5867;}
  table.kbs{width:100%;border-collapse:collapse;margin-top:14px;font-size:12.8px;}
  table.kbs th,table.kbs td{border-bottom:1px solid var(--line);padding:8px 6px;text-align:left;}
  table.kbs th{font-size:11.8px;color:var(--ink-3);font-weight:500;background:#fafcfe;}
  table.kbs td.num{color:var(--ink-3);}
  .del{border:1px solid #e6c9c9;background:#fff;color:var(--danger);
       padding:4px 9px;border-radius:7px;font-size:12px;cursor:pointer;}
  .del:hover{background:#fdeeee;}
  .empty{padding:22px 0;text-align:center;color:var(--ink-3);font-size:13px;}

  @media (max-width:640px){
    .pcard{gap:14px;padding:15px;}
    .pstats{gap:16px;}
    main{padding:16px 13px 4px;}
    footer.compose{padding:8px 13px 14px;}
    .brand p{display:none;}
    .feats{grid-template-columns:1fr;}
    .whoami span.uname{display:none;}
  }
</style>
</head>
<body>

<!-- ==================== 登录 / 注册 ==================== -->
<div id="gate">
  <div class="gate-card">
    <div class="gate-brand">
      <div class="gate-logo">CA</div>
      <div>
        <h2>CampusAgent 校园智能助手</h2>
        <p>成绩 · 课表 · 校历 · 规章制度 · 校园服务</p>
      </div>
    </div>

    <div class="tabs">
      <button id="tabLogin" class="on">登录</button>
      <button id="tabReg">注册</button>
    </div>

    <form id="formLogin" autocomplete="on">
      <div class="field">
        <label for="lAcc">学号 / 管理员账号</label>
        <input id="lAcc" placeholder="例如 3125160144" autocomplete="username">
      </div>
      <div class="field">
        <label for="lPwd">密码</label>
        <input id="lPwd" type="password" placeholder="至少 6 位" autocomplete="current-password">
      </div>
      <button class="submit" id="btnLogin" type="submit">登录</button>
    </form>

    <form id="formReg" style="display:none" autocomplete="on">
      <div class="field">
        <label for="rSid">学号</label>
        <input id="rSid" placeholder="与学籍库一致的学号" autocomplete="username">
      </div>
      <div class="field">
        <label for="rName">姓名</label>
        <input id="rName" placeholder="与学籍库一致的姓名" autocomplete="name">
      </div>
      <div class="field">
        <label for="rPwd">设置密码</label>
        <input id="rPwd" type="password" placeholder="6~64 位" autocomplete="new-password">
      </div>
      <div class="field">
        <label for="rPwd2">确认密码</label>
        <input id="rPwd2" type="password" placeholder="再输一次" autocomplete="new-password">
      </div>
      <button class="submit" id="btnReg" type="submit">注册并登录</button>
    </form>

    <div class="gate-msg" id="gateMsg"></div>

    <div class="gate-hint">
      <b>验证方式：</b>学号与姓名必须和学籍库完全一致才允许注册，防止冒用他人学号。<br>
      <b>演示账号：</b>学号 3125160144 / 姓名 雍远睿，先注册再登录；<br>
      <b>管理员：</b>账号 admin / 密码 admin@2026，可维护规章制度知识库。
    </div>
  </div>
</div>

<!-- ==================== 主界面 ==================== -->
<div class="app" id="shell" style="display:none">
  <header class="top">
    <div class="brand">
      <div class="logo">CA</div>
      <div>
        <h1>CampusAgent 校园智能助手</h1>
        <p>成绩 · 课表 · 校历 · 规章制度 · 校园服务</p>
      </div>
    </div>
    <div class="head-right">
      <div class="kb" id="kbwrap" title="规章检索模型（bge-m3 + reranker）首次加载约 20~60 秒">
        <span id="dot" class="dot"></span><span id="kbtxt">知识库加载中</span></div>
      <button class="ghost primary" id="btnKb" style="display:none">知识库维护</button>
      <div class="whoami">
        <span class="avatar" id="avatar">?</span>
        <span class="uname" id="uname">同学</span>
        <span class="role-tag" id="roletag">学生</span>
      </div>
      <button class="ghost" id="btnNew">新对话</button>
      <button class="ghost" id="btnPwd">改密码</button>
      <button class="ghost" id="btnOut">退出</button>
    </div>
  </header>

  <main id="main">
    <section class="hero" id="hero">
      <div class="pcard" id="pcard">
        <div class="who"><b id="pname">同学</b><span id="pinfo">加载中…</span></div>
        <div class="pstats" id="pstats"></div>
      </div>
      <div class="chips" id="chips">
        <button class="chip">我这学期绩点多少？</button>
        <button class="chip">我这学期课表怎么安排？</button>
        <button class="chip">重修要办什么手续？</button>
        <button class="chip">图书馆几点开门？</button>
        <button class="chip">什么时候放寒假？</button>
        <button class="chip">我高数挂了还能重修吗？</button>
      </div>
      <p class="hint" id="heroHint">可以直接追问，例如先问「数据库原理与技术考了多少分」，再问「那学分呢」。</p>
      <div class="feats">
        <div class="feat"><b>数据现查</b><span>成绩、绩点、课表直连数据库，加权与排名在 SQL 里算完再交给模型</span></div>
        <div class="feat"><b>依据可查</b><span>规章回答带 [n] 条文引用，正文里的编号能对回原文</span></div>
        <div class="feat"><b>多轮追问</b><span>“那学分呢”会先被补全成完整问题，再决定查哪一路</span></div>
      </div>
    </section>
    <div id="msgs"></div>
  </main>

  <footer class="compose">
    <div class="composer">
      <textarea id="q" rows="1" placeholder="问点什么…（Enter 发送，Shift+Enter 换行）"></textarea>
      <button id="send">发送</button>
    </div>
    <div class="foot-note">数据来自本地校园库与学校规章知识库 · 回答仅供演示</div>
  </footer>
</div>

<!-- ==================== 知识库维护面板 ==================== -->
<div class="mask" id="kbmask" style="display:none">
  <div class="panel">
    <div class="panel-head">
      <div>
        <h3>规章制度知识库</h3>
        <small id="kbsub">上传即索引，问答立即生效，无需重启服务</small>
      </div>
      <button class="ghost" id="kbClose" style="background:#eef2f7;color:#4a5867;border-color:#dfe6ef">关闭</button>
    </div>
    <div class="panel-body">
      <div class="kbstats" id="kbstatBox"></div>

      <div class="up">
        <input type="file" id="kbfile" accept=".pdf,.docx,.txt,.md">
        <button id="kbUp">上传并索引</button>
        <button id="kbReload" style="background:#fff;color:#4a5867;border:1px solid #dfe6ef">重建索引</button>
      </div>
      <div class="up-msg" id="kbmsg"></div>

      <div class="pwrow">
        <span class="pwlabel">学生忘记密码</span>
        <input id="resetAcc" placeholder="学号或账号" autocomplete="off">
        <input id="resetPwd" type="text" placeholder="新的临时密码" autocomplete="off">
        <button id="btnReset" style="background:#fff;color:#4a5867;border:1px solid #dfe6ef">重置密码</button>
      </div>
      <div class="up-msg" id="resetmsg"></div>

      <table class="kbs">
        <thead><tr><th style="width:46%">文档</th><th style="width:12%">片段</th>
          <th style="width:26%">索引时间</th><th style="width:16%">操作</th></tr></thead>
        <tbody id="kbtbody"></tbody>
      </table>
      <div class="empty" id="kbempty" style="display:none">还没有文档</div>
    </div>
  </div>
</div>

<!-- ==================== 修改密码 ==================== -->
<div class="mask" id="pwmask" style="display:none">
  <div class="pwbox">
    <h3>修改密码</h3>
    <small id="pwsub">改完之后，其他设备上的登录会失效，需要重新登录。</small>
    <label>原密码</label>
    <input id="pwOld" type="password" autocomplete="current-password">
    <label>新密码</label>
    <input id="pwNew" type="password" autocomplete="new-password" placeholder="6~64 位，别用学号或 123456">
    <label>再输一次新密码</label>
    <input id="pwNew2" type="password" autocomplete="new-password">
    <div class="msg" id="pwmsg"></div>
    <div class="pwacts">
      <button class="no" id="pwCancel">取消</button>
      <button class="ok" id="pwSave">确认修改</button>
    </div>
  </div>
</div>

<script>
const $ = id => document.getElementById(id);
let ME = null;      // 当前登录用户；令牌在 HttpOnly Cookie 里，JS 读不到，也不该读

/* 只有 ca_csrf 这枚 Cookie 是非 HttpOnly 的——它就是给前端回填请求头用的 */
function cookieVal(name){
  const m = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
  return m ? decodeURIComponent(m[1]) : '';
}

/* ---------------- 网络封装 ----------------
   认证靠同源 Cookie 自动带上，这里只补两件事：
   1) credentials:'same-origin' —— 显式写出来，以后改成跨域部署时不会被静默丢掉；
   2) X-CSRF-Token —— 写操作必须带，服务端拿它和 ca_csrf Cookie 比对。
   令牌不进 localStorage，注入脚本也偷不走。                                  */
async function api(path, opts = {}){
  const method = (opts.method || 'GET').toUpperCase();
  const headers = Object.assign({}, opts.headers || {});
  if (method !== 'GET' && method !== 'HEAD') headers['X-CSRF-Token'] = cookieVal('ca_csrf');
  if (opts.body && !(opts.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const resp = await fetch(path, Object.assign({credentials: 'same-origin'}, opts, {headers}));
  if (resp.status === 401) { logout('登录已失效，请重新登录'); throw new Error('登录已失效，请重新登录'); }
  const text = await resp.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (!resp.ok) {
    const msg = (data && (data.detail || data.message)) || ('HTTP ' + resp.status);
    throw new Error(msg);
  }
  return data;
}

/* ---------------- 登录 / 注册 ---------------- */
function gateMsg(text, cls){
  const el = $('gateMsg');
  el.textContent = text || '';
  el.className = 'gate-msg' + (cls ? ' ' + cls : '');
}

function switchTab(toReg){
  $('formLogin').style.display = toReg ? 'none' : '';
  $('formReg').style.display = toReg ? '' : 'none';
  $('tabLogin').classList.toggle('on', !toReg);
  $('tabReg').classList.toggle('on', toReg);
  gateMsg('');
}
$('tabLogin').onclick = () => switchTab(false);
$('tabReg').onclick = () => switchTab(true);

function saveSession(data){
  ME = data.user;
  $('gate').style.display = 'none';
  $('shell').style.display = 'flex';
  applyUser();
  loadProfile();
  startKbWatch();
  $('q').focus();
}

$('formLogin').onsubmit = async e => {
  e.preventDefault();
  const acc = $('lAcc').value.trim(), pwd = $('lPwd').value;
  if (!acc || !pwd) return gateMsg('请输入账号和密码', 'bad');
  $('btnLogin').disabled = true; gateMsg('登录中…');
  try {
    saveSession(await api('/api/auth/login', {
      method: 'POST', body: JSON.stringify({account: acc, password: pwd})}));
  } catch (err) {
    gateMsg(err.message || '登录失败', 'bad');
  } finally { $('btnLogin').disabled = false; }
};

$('formReg').onsubmit = async e => {
  e.preventDefault();
  const sid = $('rSid').value.trim(), name = $('rName').value.trim();
  const p1 = $('rPwd').value, p2 = $('rPwd2').value;
  if (p1 !== p2) return gateMsg('两次输入的密码不一致', 'bad');
  $('btnReg').disabled = true; gateMsg('注册中…');
  try {
    saveSession(await api('/api/auth/register', {
      method: 'POST', body: JSON.stringify({student_id: sid, name, password: p1})}));
  } catch (err) {
    gateMsg(err.message || '注册失败', 'bad');
  } finally { $('btnReg').disabled = false; }
};

function logout(msg){
  ME = null;
  localStorage.removeItem('ca_sid');
  // 让服务端把两枚 Cookie 清掉；这里不 await，网络失败也得把界面切回来
  fetch('/api/auth/logout', {
    method: 'POST', credentials: 'same-origin',
    headers: {'X-CSRF-Token': cookieVal('ca_csrf')}
  }).catch(() => {});
  $('shell').style.display = 'none';
  $('kbmask').style.display = 'none';
  $('gate').style.display = 'flex';
  $('msgs').innerHTML = '';
  $('hero').style.display = '';
  if (msg) gateMsg(msg, 'bad');
}
$('btnOut').onclick = () => logout('已退出登录');

/* ---------------- 修改密码 ---------------- */
function pwMsg(text, cls){
  const el = $('pwmsg');
  el.textContent = text || '';
  el.className = 'msg' + (cls ? ' ' + cls : '');
}

$('btnPwd').onclick = () => {
  $('pwOld').value = ''; $('pwNew').value = ''; $('pwNew2').value = '';
  $('pwsub').textContent = ME && ME.role === 'admin'
    ? '管理员账号的密码改完请自己记好——它没有绑定学号，没法靠学籍找回。'
    : '改完之后，其他设备上的登录会失效，需要重新登录。';
  pwMsg('');
  $('pwmask').style.display = 'flex';
  setTimeout(() => $('pwOld').focus(), 30);
};
$('pwCancel').onclick = () => { $('pwmask').style.display = 'none'; };
$('pwmask').onclick = e => { if (e.target === $('pwmask')) $('pwmask').style.display = 'none'; };

$('pwSave').onclick = async () => {
  const oldP = $('pwOld').value, p1 = $('pwNew').value, p2 = $('pwNew2').value;
  if (!oldP) return pwMsg('请输入原密码', 'bad');
  if (p1.length < 6) return pwMsg('新密码至少 6 位', 'bad');
  if (p1 !== p2) return pwMsg('两次输入的新密码不一致', 'bad');
  if (p1 === oldP) return pwMsg('新密码和原密码相同', 'bad');
  $('pwSave').disabled = true; pwMsg('提交中…');
  try {
    const r = await api('/api/auth/password', {
      method: 'POST', body: JSON.stringify({old_password: oldP, new_password: p1})});
    pwMsg(r.message || '密码已修改', 'good');
    setTimeout(() => { $('pwmask').style.display = 'none'; }, 900);
  } catch (e) {
    pwMsg(e.message || '修改失败', 'bad');
  } finally { $('pwSave').disabled = false; }
};

/* ---------------- 管理员：重置学生密码 ---------------- */
function resetMsg(text, cls){
  const el = $('resetmsg');
  el.textContent = text || '';
  el.className = 'up-msg' + (cls ? ' ' + cls : '');
}

$('btnReset').onclick = async () => {
  const acc = $('resetAcc').value.trim(), pwd = $('resetPwd').value;
  if (!acc) return resetMsg('填一下学号或账号', 'bad');
  if (pwd.length < 6) return resetMsg('临时密码至少 6 位', 'bad');
  if (!confirm(`把「${acc}」的密码重置为「${pwd}」？该账号其他设备会立即下线。`)) return;
  $('btnReset').disabled = true; resetMsg('重置中…');
  try {
    const r = await api('/api/auth/reset', {
      method: 'POST', body: JSON.stringify({account: acc, new_password: pwd})});
    resetMsg(`已重置：${r.display_name}（${r.account}），旧登录已失效`, 'good');
    $('resetAcc').value = ''; $('resetPwd').value = '';
  } catch (e) {
    resetMsg(e.message || '重置失败', 'bad');
  } finally { $('btnReset').disabled = false; }
};

/* ---------------- 用户信息 ---------------- */
function applyUser(){
  const name = (ME && ME.display_name) || '同学';
  $('uname').textContent = name;
  $('avatar').textContent = name.slice(0, 1);
  const isAdmin = ME && ME.role === 'admin';
  $('roletag').textContent = isAdmin ? '管理员' : '学生';
  $('btnKb').style.display = isAdmin ? '' : 'none';
  if (isAdmin && !ME.student_id) {
    $('heroHint').className = 'hint notice';
    $('heroHint').textContent =
      '当前是知识库管理员账号：可以维护规章制度库，但不能查询个人成绩与课表。要用问答请用学生账号登录。';
  }
}

async function loadProfile(){
  try {
    const p = await api('/api/profile');
    $('pname').textContent = p.name || '同学';
    $('pinfo').textContent = p.student_id
      ? `${p.student_id} · ${p.class_name || ''} · ${p.major || ''}`
      : '仅维护规章库 · 不绑定学号';
    const stats = p.admin
      ? [['知识库文档', p.docs != null ? p.docs : '—', ''], ['索引片段', p.chunks != null ? p.chunks : '—', ''],
         ['当前学期', (p.term || '').replace('学年', ' · ') || '—', '']]
      : [['平均绩点', p.gpa != null ? p.gpa.toFixed(4) : '—', ''],
         ['班级排名', p.rank != null ? p.rank : '—', ''],
         ['已修学分', p.credits || '—', ''],
         ['本学期', (p.term || '').replace('学年', ' · ') || '—', '']];
    $('pstats').innerHTML = stats.map(([k, v]) =>
      `<div class="pstat"><i>${k}</i><b>${v}</b></div>`).join('');
  } catch (e) { /* 静默：卡片不是主功能 */ }
}

/* ---------------- 知识库健康状态：轮询直到就绪 ---------------- */
let kbTimer = null, kbTries = 0, kbDone = false;

function setKb(state, text){
  const dot = $('dot'), txt = $('kbtxt'), wrap = $('kbwrap');
  dot.className = 'dot' + (state === 'ok' ? ' ok' : state === 'err' ? ' err' : '');
  txt.textContent = text || ({ok:'知识库就绪', err:'知识库异常', loading:'知识库加载中'}[state]);
  wrap.classList.toggle('retry', state === 'err');
}

async function checkKb(){
  if (kbDone) return;
  try {
    const h = await fetch('/api/health', {cache:'no-store'}).then(r => r.json());
    if (h.kb_ready) { kbDone = true; kbTimer = null; setKb('ok', '知识库就绪'); return; }
    if (h.kb_error) {
      kbTimer = null;
      $('kbwrap').title = h.kb_error;
      setKb('err', '知识库异常 · 点此重试');
      return;
    }
    kbTries++;
    setKb('loading', `知识库加载中 ${Math.round(kbTries * 1.5)}s`);
    kbTimer = setTimeout(checkKb, 1500);
  } catch (e) {
    kbTries++;
    if (kbTries < 60) kbTimer = setTimeout(checkKb, 3000);
    else setKb('err', '无法连接服务 · 点此重试');
  }
}

function startKbWatch(){
  if (kbDone) { setKb('ok', '知识库就绪'); return; }
  kbTries = 0;
  checkKb();
}

$('kbwrap').addEventListener('click', () => {
  if (!$('kbwrap').classList.contains('retry')) return;
  kbDone = false; kbTries = 0;
  setKb('loading', '重新连接中…');
  checkKb();
});

/* ---------------- 极简 Markdown 渲染（无外部依赖） ---------------- */
function esc(s){return String(s).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
function inline(s){
  return s
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\[(\d+)\]/g, '<sup class="cite">[$1]</sup>');
}
function md(src){
  const lines = String(src || '').replace(/\r/g, '').split('\n');
  const isRow = l => /^\s*\|.*\|\s*$/.test(l);
  const isSep = l => /^\s*\|[\s:\-|]+\|\s*$/.test(l);
  const cells = l => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  let html = '', i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    if (isRow(line) && i + 1 < lines.length && isSep(lines[i + 1])) {
      const head = cells(line); i += 2;
      const body = [];
      while (i < lines.length && isRow(lines[i])) { body.push(cells(lines[i])); i++; }
      html += '<table><thead><tr>' + head.map(h => `<th>${inline(esc(h))}</th>`).join('') +
              '</tr></thead><tbody>' +
              body.map(r => '<tr>' + r.map(c => `<td>${inline(esc(c))}</td>`).join('') + '</tr>').join('') +
              '</tbody></table>';
      continue;
    }
    let m = line.match(/^(#{1,4})\s+(.*)$/);
    if (m) {
      const lv = Math.min(m[1].length + 2, 5);
      html += `<h${lv}>${inline(esc(m[2]))}</h${lv}>`; i++; continue;
    }
    if (/^\s*[-*]\s+/.test(line)) {
      html += '<ul>';
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        html += '<li>' + inline(esc(lines[i].replace(/^\s*[-*]\s+/, ''))) + '</li>'; i++;
      }
      html += '</ul>'; continue;
    }
    if (/^\s*\d+[.、]\s+/.test(line)) {
      html += '<ol>';
      while (i < lines.length && /^\s*\d+[.、]\s+/.test(lines[i])) {
        html += '<li>' + inline(esc(lines[i].replace(/^\s*\d+[.、]\s+/, ''))) + '</li>'; i++;
      }
      html += '</ol>'; continue;
    }
    const buf = [];
    while (i < lines.length && lines[i].trim()
           && !/^(#{1,4}\s|\s*[-*]\s|\s*\d+[.、]\s)/.test(lines[i]) && !isRow(lines[i])) {
      buf.push(lines[i].trim()); i++;
    }
    if (buf.length) html += '<p>' + inline(esc(buf.join(' '))) + '</p>';
    else i++;
  }
  return html;
}

/* ---------------- 问答 ---------------- */
const msgs = $('msgs'), qEl = $('q'), sendBtn = $('send'), main = $('main');
const ROUTE_LABEL = {data:'查数据库', knowledge:'查规章文档', both:'两路都查', error:'出错', '-':'处理中'};
let sid = localStorage.getItem('ca_sid') || (crypto.randomUUID ? crypto.randomUUID() : 's' + Date.now());
localStorage.setItem('ca_sid', sid);
let busy = false;

function scrollBottom(){ main.scrollTop = main.scrollHeight; }

function addUser(text){
  const d = document.createElement('div');
  d.className = 'msg user';
  d.innerHTML = '<div class="bubble"></div>';
  d.querySelector('.bubble').textContent = text;
  msgs.appendChild(d); scrollBottom();
}

/* ---------------- 结构化数据卡片 ----------------
   卡片上的数字来自 tools 返回的 facts，前端直接渲染。
   模型只写解读，不复述数字——它抄错一位数，整份回答就不可信了。 */
function cardsHTML(cards){
  if (!cards || !cards.length) return '';
  return cards.map(c => {
    let body = '';
    if (c.kind === 'stat'){
      body = '<div class="kgrid">' + (c.stats || []).map(s =>
        `<div class="kstat"><div class="lb">${esc(s.label)}</div>
         <div class="vl">${esc(s.value)}${s.unit ? `<i>${esc(s.unit)}</i>` : ''}</div>
         <div class="ht">${esc(s.hint || '')}</div></div>`).join('') + '</div>';
    } else if (c.kind === 'table'){
      body = '<table class="ktable"><thead><tr>' +
        (c.columns || []).map(h => `<th>${esc(h)}</th>`).join('') + '</tr></thead><tbody>' +
        (c.rows || []).map((r, i) =>
          `<tr class="${(c.highlight || []).indexOf(i) >= 0 ? 'bad' : ''}">` +
          r.map(v => `<td>${esc(v)}</td>`).join('') + '</tr>').join('') +
        '</tbody></table>';
    } else if (c.kind === 'trend'){
      const mx = c.scale || Math.max.apply(null, (c.series || []).map(s => s.value)) || 1;
      body = '<div class="ktrend">' + (c.series || []).map(s =>
        `<div class="kbar${s.current ? ' cur' : ''}" title="${esc(s.sub || '')}">
           <div class="v">${Number(s.value).toFixed(2)}</div>
           <div class="fill" style="height:${Math.max(4, Math.round(s.value / mx * 72))}px"></div>
         </div>`).join('') + '</div><div class="klab">' +
        (c.series || []).map(s => `<span>${esc(s.label)}</span>`).join('') + '</div>';
    } else if (c.kind === 'schedule'){
      body = '<div class="ksched">' + (c.days || []).map(d =>
        `<div class="kday"><div class="dn">${esc(d.day)}</div><div class="kslots">` +
        d.items.map(it => `<div class="kslot"><b>${esc(it.course)}</b>　<em>第${esc(it.period)}节 ` +
          `${esc(it.time)} · ${esc(it.room)} · ${esc(it.teacher)}</em></div>`).join('') +
        '</div></div>').join('') + '</div>';
    } else if (c.kind === 'places'){
      body = (c.items || []).map(p =>
        `<div class="krow"><div class="d"><b>${esc(p.name)}</b>
          <small>${esc(p.location)} · ${esc(p.hours)}${p.phone ? ' · ' + esc(p.phone) : ''}</small>
          ${p.note ? `<small>${esc(p.note)}</small>` : ''}</div></div>`).join('');
    } else if (c.kind === 'timeline'){
      body = (c.items || []).map(t =>
        `<div class="krow"><div class="t">${esc(t.date)}</div>
          <div class="d">${esc(t.event)}${t.note ? `<small>${esc(t.note)}</small>` : ''}</div></div>`).join('');
    }
    return `<div class="kcard"><div class="khead"><b>${esc(c.title || '')}</b>` +
      `${c.subtitle ? `<span>${esc(c.subtitle)}</span>` : ''}</div>` +
      `<div class="kbody">${body}</div>` +
      `${c.footer ? `<div class="kfoot">${esc(c.footer)}</div>` : ''}</div>`;
  }).join('');
}

function addBot(){
  const d = document.createElement('div');
  d.className = 'msg bot';
  d.innerHTML = `<div class="card">
      <div class="meta"><span class="badge">处理中</span></div>
      <div class="stage"><span class="spin"></span><span class="stxt">正在准备…</span></div>
      <div class="cards"></div>
      <div class="answer"></div>
      <div class="src"></div>
      <div class="elapsed"></div>
      <details><summary>查看检索与工具原始结果</summary><pre>暂无</pre></details>
    </div>`;
  msgs.appendChild(d); scrollBottom();
  return {
    root: d,
    badge: d.querySelector('.badge'),
    stage: d.querySelector('.stage'),
    stxt: d.querySelector('.stxt'),
    cards: d.querySelector('.cards'),
    answer: d.querySelector('.answer'),
    src: d.querySelector('.src'),
    elapsed: d.querySelector('.elapsed'),
    summary: d.querySelector('summary'),
    pre: d.querySelector('pre'),
  };
}

let raf = null;
function paint(el, text){
  if (raf) return;
  raf = requestAnimationFrame(() => {
    raf = null;
    el.answer.innerHTML = md(text) + '<span class="caret"></span>';
    scrollBottom();
  });
}

async function ask(text){
  if (!text.trim() || busy) return;
  if (!ME) { logout('请先登录'); return; }
  busy = true; sendBtn.disabled = true; qEl.value = ''; qEl.style.height = 'auto';
  $('hero').style.display = 'none';
  addUser(text);
  const ui = addBot();

  let acc = '', metaDone = false;
  try {
    const resp = await fetch('/api/ask_stream', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': cookieVal('ca_csrf')},
      body: JSON.stringify({question: text, session_id: sid})
    });
    if (resp.status === 401) { ui.stage.remove(); logout('登录已失效，请重新登录'); return; }
    if (!resp.ok || !resp.body) throw new Error('HTTP ' + resp.status);

    const reader = resp.body.getReader();
    const dec = new TextDecoder('utf-8');
    let buf = '';

    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      buf += dec.decode(value, {stream: true});
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const block = buf.slice(0, idx); buf = buf.slice(idx + 2);
        const line = block.split('\n').find(l => l.startsWith('data: '));
        if (!line) continue;
        let ev; try { ev = JSON.parse(line.slice(6)); } catch { continue; }

        if (ev.type === 'stage') {
          ui.stxt.textContent = ev.text + '…';
        } else if (ev.type === 'meta') {
          metaDone = true;
          ui.badge.className = 'badge ' + ev.route;
          ui.badge.textContent = ROUTE_LABEL[ev.route] || ev.route;
          if (ev.rewritten && ev.rewritten !== ev.question) {
            const span = document.createElement('span');
            span.className = 'rewrite';
            span.textContent = '理解为：' + ev.rewritten;
            ui.badge.parentNode.appendChild(span);
          }
        } else if (ev.type === 'context') {
          const toolText = (ev.tools && ev.tools.length)
            ? ev.tools.map(t => `[${t.name}] ${JSON.stringify(t.args)}\n${t.result}`).join('\n\n')
            : '（未调用工具）';
          const kb = ev.knowledge || '（未检索规章）';
          ui.pre.textContent = `【工具调用】\n${toolText}\n\n【规章检索】score=${ev.kb_score}\n${kb}`;
          // 卡片在这一刻就渲染：正文还没开始生成，用户已经看到数字了
          if (ev.cards && ev.cards.length) { ui.cards.innerHTML = cardsHTML(ev.cards); scrollBottom(); }
        } else if (ev.type === 'delta') {
          acc += ev.text;
          paint(ui, acc);
        } else if (ev.type === 'done') {
          ui.stage.remove();
          ui.answer.innerHTML = md(acc);
          if (!ui.cards.innerHTML && ev.cards) ui.cards.innerHTML = cardsHTML(ev.cards);
          const list = (ev.sources || []).map(s =>
            `<div><b>[${s.index}]</b> ${s.title}${s.section ? ' · ' + s.section : ''}</div>`).join('');
          if (list) ui.src.innerHTML = '<div style="margin-bottom:5px">参考来源</div>' + list;
          const tm = ev.timings || {};
          if (tm.total) {
            const parts = [['改写', tm.condense], ['路由', tm.route], ['取数', tm.query], ['生成', tm.compose]]
              .filter(x => x[1] > 0.05).map(x => `${x[0]} ${x[1].toFixed(1)}s`);
            ui.elapsed.textContent = `总耗时 ${tm.total.toFixed(1)}s` + (parts.length ? ' · ' + parts.join(' · ') : '');
            ui.summary.textContent = `查看检索与工具原始结果 · rid ${ev.rid || '-'}`;
          }
          scrollBottom();
        }
      }
    }
    if (!metaDone) ui.badge.textContent = '已完成';
  } catch (e) {
    ui.stage.remove();
    ui.badge.className = 'badge error';
    ui.badge.textContent = '出错';
    ui.answer.innerHTML = '<p>请求失败：' + esc(e.message || e) + '</p>';
  } finally {
    busy = false; sendBtn.disabled = false; qEl.focus();
    if (acc) { ui.answer.innerHTML = md(acc); }
  }
}

sendBtn.onclick = () => ask(qEl.value);
qEl.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(qEl.value); }
});
qEl.addEventListener('input', () => {
  qEl.style.height = 'auto'; qEl.style.height = Math.min(qEl.scrollHeight, 120) + 'px';
});
document.querySelectorAll('.chip').forEach(c => c.onclick = () => ask(c.textContent));

$('btnNew').onclick = () => {
  const old = sid;
  sid = (crypto.randomUUID ? crypto.randomUUID() : 's' + Date.now());
  localStorage.setItem('ca_sid', sid);
  // 顺手让后端把这个旧会话的历史删掉，别在库里堆垃圾
  api('/api/session/clear', {method: 'POST', body: JSON.stringify({session_id: old})})
    .catch(() => {});
  msgs.innerHTML = '';
  $('hero').style.display = '';
  qEl.focus();
};

/* ---------------- 知识库维护 ---------------- */
function kbMsg(text, cls){
  const el = $('kbmsg');
  el.textContent = text || '';
  el.className = 'up-msg' + (cls ? ' ' + cls : '');
}

async function openKb(){
  $('kbmask').style.display = 'flex';
  $('kbtbody').innerHTML = '<tr><td colspan="4" class="empty">加载中…</td></tr>';
  await refreshKb();
}

async function refreshKb(){
  try {
    const data = await api('/api/kb/docs');
    const s = data.stats || {};
    $('kbstatBox').innerHTML = [
      ['文档', s.documents], ['向量片段', s.vectors], ['BM25 语料', s.bm25]
    ].map(([k, v]) => `<div class="kstat"><i>${k}</i><b>${v != null ? v : '—'}</b></div>`).join('');

    const docs = data.docs || [];
    $('kbempty').style.display = docs.length ? 'none' : '';
    $('kbtbody').innerHTML = docs.map(d => `<tr>
        <td title="${esc(d.title)}">${esc(d.title)}</td>
        <td class="num">${d.chunks}</td>
        <td class="num">${esc(d.indexed_at || '')}</td>
        <td><button class="del" data-id="${d.id}" data-title="${esc(d.title)}">删除</button></td>
      </tr>`).join('');
    $('kbtbody').querySelectorAll('.del').forEach(btn => {
      btn.onclick = async () => {
        const id = btn.dataset.id, title = btn.dataset.title;
        if (!confirm(`确定删除「${title}」及其全部片段？此操作不可恢复。`)) return;
        btn.disabled = true; btn.textContent = '删除中';
        try {
          const r = await api('/api/kb/docs/' + id, {method: 'DELETE'});
          kbMsg(`已删除「${r.title}」，索引重建 ${r.reload_ms}ms`, 'good');
          await refreshKb();
        } catch (e) {
          kbMsg('删除失败：' + e.message, 'bad');
          btn.disabled = false; btn.textContent = '删除';
        }
      };
    });
  } catch (e) {
    $('kbtbody').innerHTML = `<tr><td colspan="4" class="empty">加载失败：${esc(e.message)}</td></tr>`;
  }
}

$('btnKb').onclick = openKb;
$('kbClose').onclick = () => { $('kbmask').style.display = 'none'; };

$('kbUp').onclick = async () => {
  const f = $('kbfile').files[0];
  if (!f) return kbMsg('先选一个文件（PDF / docx / txt / md）', 'bad');
  const fd = new FormData();
  fd.append('file', f);
  $('kbUp').disabled = true;
  kbMsg(`正在上传并索引「${f.name}」，首次要算向量，请稍等…`);
  try {
    const r = await api('/api/kb/upload', {method: 'POST', body: fd});
    kbMsg(r.reused
      ? `「${r.title}」已存在相同内容，复用索引（${r.chunks} 片段）`
      : `索引完成：「${r.title}」${r.chunks} 片段，耗时 ${(r.elapsed_ms/1000).toFixed(1)}s，热重载 ${r.reload_ms}ms`,
      'good');
    $('kbfile').value = '';
    await refreshKb();
    loadProfile();
  } catch (e) {
    kbMsg('上传失败：' + e.message, 'bad');
  } finally { $('kbUp').disabled = false; }
};

$('kbReload').onclick = async () => {
  $('kbReload').disabled = true;
  kbMsg('正在重建内存索引…');
  try {
    const r = await api('/api/kb/reload', {method: 'POST'});
    kbMsg(`重建完成，用时 ${r.reload_ms}ms`, 'good');
    await refreshKb();
  } catch (e) {
    kbMsg('重建失败：' + e.message, 'bad');
  } finally { $('kbReload').disabled = false; }
};

/* ---------------- 启动 ---------------- */
async function boot(){
  try {
    const me = await api('/api/auth/me');    // 没登录/令牌过期会 401，api() 已切回登录界面
    ME = me.user;
    $('gate').style.display = 'none';
    $('shell').style.display = 'flex';
    applyUser();
    loadProfile();
    startKbWatch();
    $('q').focus();
  } catch (e) {
    if ($('gate').style.display === 'none') logout('');
  }
}
boot();

/* 支持 http://127.0.0.1:8030/#q=问题 直接提问（演示/分享用） */
const autoQ = decodeURIComponent((location.hash.match(/^#q=(.+)$/) || [])[1] || '');
if (autoQ) {
  history.replaceState(null, '', location.pathname);
  setTimeout(() => { if (ME) ask(autoQ); }, 800);
}
</script>
</body>
</html>
"""
