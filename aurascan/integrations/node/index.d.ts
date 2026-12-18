export interface FaceIdOptions { url: string; secretKey?: string; clientId?: string; clientSecret?: string; scopes?: string; timeoutMs?: number; }
export interface FaceIdClaims {
  sub: string; name?: string; given_name?: string; family_name?: string; preferred_username?: string; email?: string;
  external_id?: string; person_code?: string; role?: string; group?: string; amr?: string[]; acr?: string; auth_time?: number; [k: string]: unknown;
}
export class FaceIdError extends Error { status: number; data: any; }
export class FaceId {
  constructor(opts: FaceIdOptions);
  verifyToken(token: string, consume?: boolean): Promise<{ valid: boolean; reason?: string; payload?: any }>;
  linkFace(challengeId: string, person: Record<string, any>): Promise<any>;
  addFaces(personId: number | string, challengeId: string): Promise<any>;
  lookup(identifier: string): Promise<any | null>;
  person(personId: number | string): Promise<any>;
  searchImage(image: string, reason: string, topK?: number): Promise<any>;
  setPassword(personId: number | string, password: string): Promise<any>;
  deletePerson(personId: number | string): Promise<any>;
  health(): Promise<any>;
  discovery(): Promise<any>;
  authorizationUrl(redirectUri: string, extra?: Record<string, string>): Promise<{ url: string; state: string; nonce: string; codeVerifier: string }>;
  exchangeCode(code: string, redirectUri: string, codeVerifier: string, nonce: string): Promise<{ claims: FaceIdClaims; accessToken: string; idToken: string }>;
  verifyIdToken(jwt: string, nonce?: string): Promise<FaceIdClaims>;
}
export function faceIdExpress(app: any, faceid: FaceId, opts: {
  baseUrl: string; prefix?: string; findUser: (claims: FaceIdClaims) => Promise<any> | any;
  onLogin: (req: any, user: any, claims: FaceIdClaims) => Promise<void> | void; successRedirect?: string; failureRedirect?: string;
}): void;
