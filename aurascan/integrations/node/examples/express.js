// npm i express express-session   (and copy faceid-node into your project, or npm i ./faceid-node)
const express = require("express");
const session = require("express-session");
const { FaceId, faceIdExpress } = require("faceid-node");

const app = express();
app.use(express.json());
app.use(session({ secret: process.env.SESSION_SECRET, resave: false, saveUninitialized: false }));

const faceid = new FaceId({
  url: process.env.FACEID_URL,
  secretKey: process.env.FACEID_SECRET_KEY,
  clientId: process.env.FACEID_CLIENT_ID,
  clientSecret: process.env.FACEID_CLIENT_SECRET,
});

faceIdExpress(app, faceid, {
  baseUrl: "https://portal.myschool.ac.ke",
  findUser: async (c) => (await db.users.findByFaceId(c.sub)) || (await db.users.findById(c.external_id)) || (await db.users.findByEmail(c.email)),
  onLogin: (req, user) => { req.session.userId = user.id; },
  successRedirect: "/dashboard",
});

// Login page: <a href="/auth/faceid/redirect">Sign in with AuraScan</a>
// Face step-up for a sensitive page: redirect to /auth/faceid/redirect?step_up=1
app.listen(3000);
