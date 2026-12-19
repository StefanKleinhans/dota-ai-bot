// Minimal type declarations for the Dota 2 bot scripting API.
// Only what the shim uses, so add entries as they're needed.
// Reference: https://developer.valvesoftware.com/wiki/Dota_Bot_Scripting
//
// Global functions take `this: void` so TypeScriptToLua calls them as plain
// functions (`GetBot()`), while interface methods compile to colon calls
// (`bot:GetLocation()`), which is what the engine expects.

declare interface Vector {
  x: number;
  y: number;
  z: number;
}

declare interface Unit {
  GetLocation(): Vector;
  GetHealth(): number;
  GetMaxHealth(): number;
  GetMana(): number;
  GetMaxMana(): number;
  IsAlive(): boolean;
  GetUnitName(): string;
  GetPlayerID(): number;
  GetTeam(): number;
  GetLevel(): number;
  GetGold(): number;
  GetAttackRange(): number;
  GetAttackDamage(): number;
  GetCurrentMovementSpeed(): number;
  GetAttackPoint(): number;
  GetAttackProjectileSpeed(): number;
  GetSecondsPerAttack(): number;
  GetLastHits(): number;
  /** The unit this one is attacking, or nil. */
  GetAttackTarget(): Unit | undefined;
  /** On the GameTime() clock. */
  GetLastAttackTime(): number;
  GetAnimActivity(): number;
  /** Progress through the current animation, 0 to 1. */
  GetAnimCycle(): number;
  GetIncomingTrackingProjectiles(): TrackingProjectile[] | undefined;
  WasRecentlyDamagedByAnyHero(seconds: number): boolean;
  WasRecentlyDamagedByCreep(seconds: number): boolean;
  WasRecentlyDamagedByTower(seconds: number): boolean;
  /** Radius is capped at 1600 by the engine. May return nil. */
  GetNearbyHeroes(radius: number, enemies: boolean, mode: number): Unit[] | undefined;
  GetNearbyLaneCreeps(radius: number, enemies: boolean): Unit[] | undefined;
  GetNearbyTowers(radius: number, enemies: boolean): Unit[] | undefined;
  Action_MoveToLocation(location: Vector): void;
  Action_ClearActions(stop: boolean): void;
  Action_AttackUnit(target: Unit, once: boolean): void;
}

declare interface TrackingProjectile {
  location: Vector;
  caster?: Unit;
  is_attack: boolean;
}

declare const BOT_MODE_NONE: number;

declare interface HTTPResult {
  StatusCode: number;
  Body?: string;
}

declare interface HTTPRequest {
  SetHTTPRequestRawPostBody(contentType: string, body: string): void;
  Send(callback: (this: void, result: HTTPResult) => void): void;
}

declare const TEAM_RADIANT: number;
declare const TEAM_DIRE: number;

declare function Vector(this: void, x: number, y: number, z: number): Vector;
declare function GetBot(this: void): Unit;
declare function GetTeam(this: void): number;
declare function GetAncient(this: void, team: number): Unit | undefined;
declare function DotaTime(this: void): number;
declare function GameTime(this: void): number;
declare function RealTime(this: void): number;
declare function GetScriptDirectory(this: void): string;
declare function GetTeamPlayers(this: void, team: number): number[];
declare function IsPlayerBot(this: void, playerId: number): boolean;
declare function SelectHero(this: void, playerId: number, heroName: string): void;
declare function GetSelectedHeroName(this: void, playerId: number): string | undefined;
/** Localhost only; url looks like ":8765/tick". May be missing in some builds. */
declare const CreateHTTPRequest: ((this: void, url: string) => HTTPRequest) | undefined;
declare function print(this: void, ...args: unknown[]): void;
