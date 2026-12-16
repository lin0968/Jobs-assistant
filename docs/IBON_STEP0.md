# 7-ELEVEN ibon cloud print: what we may do (checked 16 December 2026)

Why the assistant does **not** upload documents to 7-ELEVEN by itself, and what would make that possible. Read on
7-ELEVEN's own public pages from the development pod (EU-RO-1). Nothing was uploaded: the upload page was opened, a
test file was chosen with every sending request blocked, and 「確認上傳」 was never pressed.

## Terms
Service: ibon雲端列印網, https://print.ibon.com.tw, operated by 安源資訊股份有限公司.

1. Terms of use (服務條款) §15, last sentence:
   > 本網站只提供消費者以登入的方式使用的服務，若以其他任何方式進入本網站系統，本公司將追究該人員相關之法律責任。

   (The site only offers services that consumers use by logging in; whoever enters the system in any other way will be
   held legally liable.)
2. The consent form every uploader has to tick (檔案上傳及下載申請同意書) repeats that sentence (貳.一) and adds (壹.二):
   > 本服務僅供非營利目的之使用，嚴禁任何未經授權之商業行為及其他不符合本服務使用目的之行為。

   (Non-profit use only; unauthorised commercial activity and any use outside the service's purpose are forbidden.)
   Pressing 「送出」 means the person has read and accepts it.
3. Both forbid reverse engineering of the site's functions and programs.
4. robots.txt disallows `/api/` for all agents (the upload page itself is allowed).

No sentence names bots or automation. We still read it as a no: entry other than by a logged-in consumer is excluded, the
consent must come from the person, and 7-ELEVEN offers system access separately, with an application and a contract.

**Consequence:** no browser automation, on the server or in a hidden window of the desktop app. The person uploads the file;
the assistant prepares it and looks after the pickup code (docs/IBON.md).

## The page
| | |
|---|---|
| Loads from the EU pod | yes, about 1 s |
| Log-in | not asked for before the upload button |
| Human check | Cloudflare Turnstile is part of the page (message 「人機驗證失敗，請重新驗證」); it was not active up to the upload button. What happens after pressing it is unknown |
| Fields | file picker; switch 「開放ibon下載權限」, **on** by default (anyone with the code may download the file at a machine); consent tick box; 「預選列印規格」 and 「確認上傳」. No name, no e-mail |
| Limits | 8 files, 15 MB together; pdf, doc(x), xls(x), ppt(x), txt, ini, jpg, jpeg, bmp, gif, png |
| Validity | 72 hours, then deleted; about 5 minutes until a file can be printed |
| Pickup code | the status page takes at most 10 characters; no notice is sent any more, the user has to note the code |
| Result page | **not seen**, because nothing was uploaded |
| Prices | A4 black-and-white NT$3, colour NT$10; A3 NT$4 and NT$20 per page |

## Official ways to a fully automatic upload
1. **ibon file upload Open API** (https://print.ibon.com.tw/openapi): made for "system integration"; a system uploads a file
   and gets the print code. Steps on the page: company form, sign and return the document sent by e-mail, review (usually
   2-3 working days), client id and key, allow-list of up to 5 addresses. It needs a company with a tax number.
2. **E-mail:** https://print.ibon.com.tw/spec says files can be mailed to `ibon@ibon.com.tw` (attachments only, up to 10,
   10 MB together, valid 72 hours); the system answers with the notice that contains the code. The assistant would need its
   own mailbox. Not tested. One open point: the upload page says notices are no longer sent for web uploads, so one test mail has
   to show that the e-mail answer still works.

Either one would be a second provider next to `IbonGuidedProvider` (vv/cloudprint/provider.py).
