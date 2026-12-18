# faceid-node: AuraScan for Node.js (no dependencies, Node 18+)

```bash
npm i ./faceid-node        # copy integrations/node into your project as faceid-node
```
```js
const { FaceId, faceIdExpress } = require("faceid-node");
const faceid = new FaceId({ url: process.env.FACEID_URL, secretKey: process.env.FACEID_SECRET_KEY,
                            clientId: process.env.FACEID_CLIENT_ID, clientSecret: process.env.FACEID_CLIENT_SECRET });

// Express (needs express.json() and express-session)
faceIdExpress(app, faceid, {
  baseUrl: "https://portal.myorg.ac.ke",
  findUser: async (claims) => db.users.findOne({ employeeNo: claims.external_id }),
  onLogin: (req, user) => { req.session.userId = user.id; },
  successRedirect: "/dashboard",
});
// <a href="/auth/faceid/redirect">Sign in with AuraScan</a>       redirect URL: https://YOUR-APP/auth/faceid/callback
// Face step-up for a sensitive page: /auth/faceid/redirect?step_up=1

// Any framework (Nest, Fastify, Next.js API routes): use the client directly
await faceid.verifyToken(token);          // token from the faceauth.js button
await faceid.lookup("EMP-0042");
await faceid.searchImage(dataUrl, "Visitor check");
```
TypeScript types: `index.d.ts`. Full example: `examples/express.js`.
