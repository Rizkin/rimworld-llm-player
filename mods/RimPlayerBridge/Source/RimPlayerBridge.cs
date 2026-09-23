using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Threading.Tasks;
using HarmonyLib;
using Newtonsoft.Json;
using RimWorld;
using RimWorld.Planet;
using RIMAPI.Core;
using Verse;
using Verse.AI;
using Verse.AI.Group;

namespace RimPlayerBridge
{
    internal static class BridgeLog
    {
        private static readonly string Path = @"D:\Rim_worldplayer\runtime\bridge_debug.log";

        public static void Write(string message)
        {
            try
            {
                File.AppendAllText(Path, DateTime.UtcNow.ToString("o") + " " + message + Environment.NewLine);
            }
            catch
            {
                // ignore disk errors
            }
            try
            {
                Log.Message("[RimPlayerBridge] " + message);
            }
            catch
            {
                // Verse.Log may be unavailable very early
            }
        }

        public static void Error(string message)
        {
            try
            {
                File.AppendAllText(Path, DateTime.UtcNow.ToString("o") + " ERROR " + message + Environment.NewLine);
            }
            catch
            {
            }
            try
            {
                Log.Error("[RimPlayerBridge] " + message);
            }
            catch
            {
            }
        }
    }

    /// <summary>
    /// RIMAPI discovers extensions during its own init, before this assembly is loaded.
    /// Harmony postfix on ApiServer.Start re-registers after the HTTP server is live.
    /// </summary>
    public sealed class RimPlayerBridgeMod : Mod
    {
        public RimPlayerBridgeMod(ModContentPack content) : base(content)
        {
            BridgeLog.Write("Mod constructed");
            try
            {
                var harmony = new Harmony("rimplayer.bridge");
                var apiServerType = typeof(IRimApiExtension).Assembly.GetType("RIMAPI.Core.ApiServer", throwOnError: false);
                if (apiServerType == null)
                {
                    BridgeLog.Error("RIMAPI.Core.ApiServer type missing; cannot patch Start");
                    return;
                }
                var start = AccessTools.Method(apiServerType, "Start");
                if (start == null)
                {
                    BridgeLog.Error("ApiServer.Start method missing");
                    return;
                }
                harmony.Patch(start, postfix: new HarmonyMethod(typeof(ApiServerStartPatch), nameof(ApiServerStartPatch.Postfix)));
                BridgeLog.Write("Patched ApiServer.Start for late extension registration");

                var outdoorTemp = AccessTools.PropertyGetter(typeof(MapTemperature), "OutdoorTemp");
                if (outdoorTemp != null)
                {
                    harmony.Patch(
                        outdoorTemp,
                        postfix: new HarmonyMethod(
                            typeof(OutdoorTempOverridePatch),
                            nameof(OutdoorTempOverridePatch.Postfix)));
                    BridgeLog.Write("Patched MapTemperature.OutdoorTemp for set-temperature");
                }
                else
                {
                    BridgeLog.Error("MapTemperature.OutdoorTemp getter missing");
                }
            }
            catch (Exception ex)
            {
                BridgeLog.Error("Harmony patch failed: " + ex);
            }
        }
    }

    internal static class ApiServerStartPatch
    {
        public static void Postfix(object __instance)
        {
            ExtensionRegistration.EnsureRegistered(__instance, "ApiServer.Start postfix");
        }
    }

    /// <summary>
    /// Backup registration path if Start was already running before our patch applied.
    /// </summary>
    public sealed class RimPlayerBridgeGameComponent : GameComponent
    {
        private int _attempts;

        public RimPlayerBridgeGameComponent(Game game)
        {
            _ = game;
        }

        public override void FinalizeInit()
        {
            base.FinalizeInit();
            TryFromGameComponent();
        }

        public override void GameComponentTick()
        {
            if (ExtensionRegistration.Registered || _attempts >= 180)
            {
                return;
            }
            if (Find.TickManager != null && Find.TickManager.TicksGame % 30 == 0)
            {
                TryFromGameComponent();
            }
        }

        private void TryFromGameComponent()
        {
            _attempts++;
            try
            {
                var game = Current.Game;
                if (game == null)
                {
                    return;
                }
                var componentType = typeof(IRimApiExtension).Assembly.GetType("RIMAPI.RIMAPI_GameComponent", throwOnError: false);
                if (componentType == null)
                {
                    return;
                }
                object component = null;
                foreach (var item in game.components)
                {
                    if (item != null && componentType.IsInstanceOfType(item))
                    {
                        component = item;
                        break;
                    }
                }
                if (component == null)
                {
                    return;
                }
                var serverField = componentType.GetField(
                    "_apiServer",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                var server = serverField?.GetValue(component);
                if (server == null)
                {
                    return;
                }
                ExtensionRegistration.EnsureRegistered(server, "GameComponent");
            }
            catch (Exception ex)
            {
                BridgeLog.Error("GameComponent registration failed: " + ex);
            }
        }
    }

    internal static class ExtensionRegistration
    {
        private static readonly object Gate = new object();
        public static bool Registered { get; private set; }

        public static void EnsureRegistered(object apiServer, string source)
        {
            if (apiServer == null)
            {
                return;
            }
            lock (Gate)
            {
                try
                {
                    var serverType = apiServer.GetType();
                    if (HasBridge(apiServer, serverType) && RoutesLikelyPresent(apiServer, serverType))
                    {
                        Registered = true;
                        return;
                    }

                    var bridgeExt = new RimPlayerBridgeExtension();
                    var testExt = new RimPlayerTestExtension();
                    var register = serverType.GetMethod(
                        "RegisterExtension",
                        BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
                        null,
                        new[] { typeof(IRimApiExtension) },
                        null)
                        ?? serverType
                            .GetMethods(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)
                            .FirstOrDefault(m => m.Name == "RegisterExtension" && m.GetParameters().Length == 1);
                    if (register == null)
                    {
                        BridgeLog.Error("RegisterExtension missing (" + source + ")");
                        return;
                    }
                    register.Invoke(apiServer, new object[] { bridgeExt });
                    register.Invoke(apiServer, new object[] { testExt });

                    var registryField = serverType.GetField(
                        "_extensionRegistry",
                        BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                    var registry = registryField?.GetValue(apiServer);
                    if (registry != null)
                    {
                        var initializedField = registry.GetType().GetField(
                            "_initialized",
                            BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                        if (initializedField != null && initializedField.FieldType == typeof(bool))
                        {
                            initializedField.SetValue(registry, false);
                            BridgeLog.Write("Cleared ExtensionRegistry._initialized");
                        }
                        InvokeNoArgs(registry.GetType(), registry, "DiscoverExtensions");
                        TryInitializeExtensionEndpoints(registry, apiServer, serverType);
                    }

                    InvokeNoArgs(serverType, apiServer, "InitializeExtensions");
                    InvokeNoArgs(serverType, apiServer, "RefreshRoutes");
                    // Must be last: RefreshRoutes rebuilds from registry and can drop manual routes.
                    TryDirectRegisterEndpoints(apiServer, serverType, bridgeExt);
                    TryDirectRegisterTestEndpoints(apiServer, serverType, testExt);

                    Registered = true;
                    BridgeLog.Write(
                        "Extension registered via "
                        + source
                        + " hasBridge="
                        + HasBridge(apiServer, serverType));
                }
                catch (Exception ex)
                {
                    BridgeLog.Error("EnsureRegistered failed (" + source + "): " + ex);
                }
            }
        }

        private static void TryDirectRegisterEndpoints(object apiServer, Type serverType, IRimApiExtension extension)
        {
            try
            {
                var asm = serverType.Assembly;
                var extRouterType = asm.GetType("RIMAPI.Core.ExtensionRouter", throwOnError: false);
                if (extRouterType == null)
                {
                    BridgeLog.Error("ExtensionRouter type missing");
                    return;
                }
                var mainRouterField = serverType.GetField(
                    "_router",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                var mainRouter = mainRouterField?.GetValue(apiServer);
                var spField = serverType.GetField(
                    "_serviceProvider",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                var serviceProvider = spField?.GetValue(apiServer);

                object extRouter = null;
                object docExport = null;
                foreach (var fieldName in new[] { "_docExportService", "DocExportService", "_documentationExportService" })
                {
                    var f = serverType.GetField(
                        fieldName,
                        BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                    if (f != null)
                    {
                        docExport = f.GetValue(apiServer);
                        break;
                    }
                }
                // Also search nested registry / documentation service types.
                if (docExport == null)
                {
                    foreach (var f in serverType.GetFields(BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public))
                    {
                        if (f.FieldType.Name.IndexOf("Doc", StringComparison.OrdinalIgnoreCase) >= 0
                            || f.FieldType.Name.IndexOf("Documentation", StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            docExport = f.GetValue(apiServer);
                            BridgeLog.Write("Using doc service field " + f.Name + " type=" + f.FieldType.FullName);
                            break;
                        }
                    }
                }

                if (docExport == null)
                {
                    var docType = asm.GetType("RIMAPI.Core.ExtensionDocumentationService", throwOnError: false);
                    if (docType != null)
                    {
                        try
                        {
                            docExport = Activator.CreateInstance(docType);
                            BridgeLog.Write("Created ExtensionDocumentationService via Activator");
                        }
                        catch (Exception createEx)
                        {
                            BridgeLog.Write("Activator ExtensionDocumentationService failed: " + createEx.Message);
                            // Prefer null over failing the whole registration — ctor may accept null.
                            docExport = null;
                        }
                    }
                }

                BridgeLog.Write(
                    "DirectRegister mainRouterNull="
                    + (mainRouter == null)
                    + " spNull="
                    + (serviceProvider == null)
                    + " docNull="
                    + (docExport == null));

                foreach (var ctor in extRouterType.GetConstructors(
                             BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic))
                {
                    var ps = ctor.GetParameters();
                    BridgeLog.Write(
                        "ExtensionRouter ctor params="
                        + string.Join(",", ps.Select(p => p.ParameterType.Name)));
                    try
                    {
                        if (ps.Length == 4)
                        {
                            extRouter = ctor.Invoke(
                                new[]
                                {
                                    mainRouter,
                                    extension.ExtensionId,
                                    serviceProvider,
                                    docExport,
                                });
                        }
                        else if (ps.Length == 3)
                        {
                            extRouter = ctor.Invoke(
                                new[] { mainRouter, extension.ExtensionId, serviceProvider });
                        }
                        else if (ps.Length == 2)
                        {
                            extRouter = ctor.Invoke(new[] { mainRouter, extension.ExtensionId });
                        }
                    }
                    catch (Exception ctorEx)
                    {
                        BridgeLog.Write("ExtensionRouter ctor failed: " + ctorEx);
                        extRouter = null;
                    }
                    if (extRouter != null)
                    {
                        break;
                    }
                }
                if (extRouter == null)
                {
                    BridgeLog.Error("Could not construct ExtensionRouter");
                    return;
                }
                extension.RegisterEndpoints((IExtensionRouter)extRouter);
                BridgeLog.Write("Direct RegisterEndpoints invoked on ExtensionRouter");

                // Belt-and-suspenders: register absolute paths on the main Router.
                // ExtensionRouter alone can leave POSTs unreachable after RefreshRoutes.
                if (mainRouter != null)
                {
                    var addRoute = mainRouter.GetType().GetMethod(
                        "AddRoute",
                        BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                    if (addRoute != null)
                    {
                        void Add(string method, string path, Func<HttpListenerContext, Task> handler)
                        {
                            try
                            {
                                addRoute.Invoke(mainRouter, new object[] { method, path, handler });
                                BridgeLog.Write("AddRoute " + method + " " + path);
                            }
                            catch (Exception addEx)
                            {
                                BridgeLog.Write("AddRoute failed " + method + " " + path + ": " + addEx.Message);
                            }
                        }

                        Func<HttpListenerContext, Task> health = HealthEndpoints.Health;
                        Func<HttpListenerContext, Task> nameFaction = NamingEndpoints.NameFaction;
                        Func<HttpListenerContext, Task> nameSettlement = NamingEndpoints.NameSettlement;
                        Func<HttpListenerContext, Task> nameBoth = NamingEndpoints.NameFactionAndSettlement;
                        foreach (var prefix in new[]
                                 {
                                     "/api/extensions/rimplayer-bridge",
                                     "/extensions/rimplayer-bridge",
                                 })
                        {
                            Add("GET", prefix + "/health", health);
                            Add("POST", prefix + "/naming/faction", nameFaction);
                            Add("POST", prefix + "/naming/settlement", nameSettlement);
                            Add("POST", prefix + "/naming/faction-and-settlement", nameBoth);
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                BridgeLog.Error("TryDirectRegisterEndpoints failed: " + ex);
            }
        }

        private static void TryDirectRegisterTestEndpoints(object apiServer, Type serverType, IRimApiExtension extension)
        {
            try
            {
                var asm = serverType.Assembly;
                var extRouterType = asm.GetType("RIMAPI.Core.ExtensionRouter", throwOnError: false);
                if (extRouterType == null)
                {
                    return;
                }
                var mainRouterField = serverType.GetField(
                    "_router",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                var mainRouter = mainRouterField?.GetValue(apiServer);
                var spField = serverType.GetField(
                    "_serviceProvider",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                var serviceProvider = spField?.GetValue(apiServer);

                object extRouter = null;
                foreach (var ctor in extRouterType.GetConstructors(
                             BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic))
                {
                    try
                    {
                        var parms = ctor.GetParameters();
                        if (parms.Length == 3 && serviceProvider != null)
                        {
                            extRouter = ctor.Invoke(new[] { mainRouter, extension.ExtensionId, serviceProvider });
                        }
                        else if (parms.Length == 2)
                        {
                            extRouter = ctor.Invoke(new[] { mainRouter, extension.ExtensionId });
                        }
                        if (extRouter != null)
                        {
                            break;
                        }
                    }
                    catch
                    {
                        extRouter = null;
                    }
                }
                if (extRouter != null)
                {
                    extension.RegisterEndpoints((IExtensionRouter)extRouter);
                    BridgeLog.Write("Direct RegisterEndpoints invoked for rimplayer-test");
                }

                if (mainRouter != null)
                {
                    var addRoute = mainRouter.GetType().GetMethod(
                        "AddRoute",
                        BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                    if (addRoute != null)
                    {
                        void Add(string method, string path, Func<HttpListenerContext, Task> handler)
                        {
                            try
                            {
                                addRoute.Invoke(mainRouter, new object[] { method, path, handler });
                                BridgeLog.Write("AddRoute " + method + " " + path);
                            }
                            catch (Exception addEx)
                            {
                                BridgeLog.Write("AddRoute failed " + method + " " + path + ": " + addEx.Message);
                            }
                        }

                        Func<HttpListenerContext, Task> health = TestHealthEndpoints.Health;
                        Func<HttpListenerContext, Task> clearRaid = ClearRaidEndpoints.ClearRaid;
                        Func<HttpListenerContext, Task> injure = InjureEndpoints.Injure;
                        Func<HttpListenerContext, Task> fire = FireEndpoints.Ignite;
                        Func<HttpListenerContext, Task> extinguish = FireEndpoints.Extinguish;
                        Func<HttpListenerContext, Task> listFires = FireEndpoints.ListFires;
                        Func<HttpListenerContext, Task> foodDeplete = FoodDepleteEndpoints.Deplete;
                        Func<HttpListenerContext, Task> clearManhunters = ClearManhuntersEndpoints.Clear;
                        Func<HttpListenerContext, Task> setTemperature = TemperatureEndpoints.Set;
                        Func<HttpListenerContext, Task> clearTemperature = TemperatureEndpoints.Clear;
                        // Absolute AddRoute is required: ExtensionRouter POSTs can be dropped
                        // after RefreshRoutes (same pattern as set-temperature).
                        Func<HttpListenerContext, Task> createPowerFixture = PowerFixtureEndpoints.Create;
                        Func<HttpListenerContext, Task> destroyPowerFixture = PowerFixtureEndpoints.Destroy;
                        Func<HttpListenerContext, Task> createTempShelter =
                            TemperatureShelterFixtureEndpoints.Create;
                        Func<HttpListenerContext, Task> destroyTempShelter =
                            TemperatureShelterFixtureEndpoints.Destroy;
                        foreach (var prefix in new[]
                                 {
                                     "/api/extensions/rimplayer-test",
                                     "/extensions/rimplayer-test",
                                 })
                        {
                            Add("GET", prefix + "/health", health);
                            Add("POST", prefix + "/clear-raid", clearRaid);
                            Add("POST", prefix + "/injure", injure);
                            Add("POST", prefix + "/fire", fire);
                            Add("POST", prefix + "/extinguish-fire", extinguish);
                            Add("GET", prefix + "/fires", listFires);
                            Add("POST", prefix + "/food-deplete", foodDeplete);
                            Add("POST", prefix + "/clear-manhunters", clearManhunters);
                            Add("POST", prefix + "/set-temperature", setTemperature);
                            Add("POST", prefix + "/clear-temperature", clearTemperature);
                            Add("POST", prefix + "/create-power-fixture", createPowerFixture);
                            Add("POST", prefix + "/destroy-power-fixture", destroyPowerFixture);
                            Add("POST", prefix + "/create-temperature-shelter-fixture", createTempShelter);
                            Add("POST", prefix + "/destroy-temperature-shelter-fixture", destroyTempShelter);
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                BridgeLog.Error("TryDirectRegisterTestEndpoints failed: " + ex);
            }
        }

        private static bool HasBridge(object apiServer, Type serverType)
        {
            var getExtensions = serverType.GetMethod(
                "GetExtensions",
                BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            if (getExtensions == null)
            {
                return false;
            }
            var listed = getExtensions.Invoke(apiServer, null);
            if (listed is not System.Collections.IEnumerable enumerable)
            {
                return false;
            }
            foreach (var item in enumerable)
            {
                if (item == null)
                {
                    continue;
                }
                var idProp = item.GetType().GetProperty("ExtensionId");
                if (idProp?.GetValue(item)?.ToString() == "rimplayer-bridge")
                {
                    return true;
                }
            }
            return false;
        }

        private static bool RoutesLikelyPresent(object apiServer, Type serverType)
        {
            // Best-effort: if RegisterExtension alone is not enough, HasBridge may be true
            // while routes are missing; always allow re-entry until Registered sticks after
            // a full EnsureRegistered pass.
            return Registered;
        }

        private static void InvokeNoArgs(Type type, object instance, string methodName)
        {
            var method = type.GetMethod(
                methodName,
                BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
                null,
                Type.EmptyTypes,
                null);
            method?.Invoke(instance, null);
        }

        private static void TryInitializeExtensionEndpoints(object registry, object apiServer, Type serverType)
        {
            var initEndpoints = registry.GetType().GetMethod(
                "InitializeExtensionEndpoints",
                BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            if (initEndpoints == null)
            {
                return;
            }
            var parameters = initEndpoints.GetParameters();
            if (parameters.Length == 0)
            {
                initEndpoints.Invoke(registry, null);
                return;
            }
            if (parameters.Length == 1)
            {
                var spField = serverType.GetField(
                    "_serviceProvider",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                var routerField = serverType.GetField(
                    "_router",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                foreach (var candidate in new[] { spField?.GetValue(apiServer), routerField?.GetValue(apiServer), apiServer })
                {
                    if (candidate == null)
                    {
                        continue;
                    }
                    try
                    {
                        initEndpoints.Invoke(registry, new[] { candidate });
                        return;
                    }
                    catch
                    {
                        // try next candidate
                    }
                }
            }
        }
    }

    public sealed class RimPlayerBridgeExtension : IRimApiExtension
    {
        public string ExtensionId => "rimplayer-bridge";
        public string ExtensionName => "RimPlayer Bridge";
        public string Version => "1.0.0";

        public void RegisterServices(IServiceCollection services)
        {
        }

        public void RegisterEvents(IEventRegistry eventRegistry)
        {
        }

        public void RegisterEndpoints(IExtensionRouter router)
        {
            router.Get("/health", HealthEndpoints.Health);
            router.Post("/naming/faction", NamingEndpoints.NameFaction);
            router.Post("/naming/settlement", NamingEndpoints.NameSettlement);
            router.Post("/naming/faction-and-settlement", NamingEndpoints.NameFactionAndSettlement);
        }
    }

    internal static class HealthEndpoints
    {
        public static async Task Health(HttpListenerContext context)
        {
            await context.SendSuccess(new
            {
                extension = "rimplayer-bridge",
                status = "ok"
            });
        }
    }

    internal static class NamingEndpoints
    {
        public static async Task NameFaction(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<FactionNameRequest>();
                if (body == null || string.IsNullOrWhiteSpace(body.name))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "name is required");
                    return;
                }
                var name = body.name.Trim();
                if (!NamePlayerFactionDialogUtility.IsValidName(name))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "invalid faction name");
                    return;
                }
                NamePlayerFactionDialogUtility.Named(name);
                var player = Faction.OfPlayer;
                await context.SendSuccess(new
                {
                    faction_name = player != null ? player.Name : name,
                    has_name = player != null && player.HasName
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] faction naming failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        public static async Task NameSettlement(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<SettlementNameRequest>();
                if (body == null || string.IsNullOrWhiteSpace(body.name))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "name is required");
                    return;
                }
                var settlement = FindSettlement(body.settlement_id, body.tile_id);
                if (settlement == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "player settlement not found");
                    return;
                }
                var name = body.name.Trim();
                if (!NamePlayerSettlementDialogUtility.IsValidName(name))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "invalid settlement name");
                    return;
                }
                NamePlayerSettlementDialogUtility.Named(settlement, name);
                await context.SendSuccess(new
                {
                    settlement_id = settlement.ID,
                    tile_id = settlement.Tile,
                    settlement_name = settlement.Name,
                    has_name = settlement.HasName
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] settlement naming failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        public static async Task NameFactionAndSettlement(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<FactionAndSettlementNameRequest>();
                if (body == null
                    || string.IsNullOrWhiteSpace(body.faction_name)
                    || string.IsNullOrWhiteSpace(body.settlement_name))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "faction_name and settlement_name are required");
                    return;
                }
                var settlement = FindSettlement(body.settlement_id, body.tile_id);
                if (settlement == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "player settlement not found");
                    return;
                }
                var factionName = body.faction_name.Trim();
                var settlementName = body.settlement_name.Trim();
                if (!NamePlayerFactionDialogUtility.IsValidName(factionName)
                    || !NamePlayerSettlementDialogUtility.IsValidName(settlementName))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "invalid name");
                    return;
                }
                NamePlayerFactionDialogUtility.Named(factionName);
                NamePlayerSettlementDialogUtility.Named(settlement, settlementName);
                var player = Faction.OfPlayer;
                if (player == null || !player.HasName || player.Name != factionName || !settlement.HasName)
                {
                    await context.SendError(HttpStatusCode.Conflict, "NAMING_PARTIAL_FAILURE");
                    return;
                }
                await context.SendSuccess(new
                {
                    faction_name = player.Name,
                    settlement_id = settlement.ID,
                    tile_id = settlement.Tile,
                    settlement_name = settlement.Name
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] combined naming failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static Settlement FindSettlement(int? settlementId, int? tileId)
        {
            var settlements = Find.WorldObjects.SettlementBases
                .OfType<Settlement>()
                .Where(item => item.Faction != null && item.Faction.IsPlayer)
                .ToList();
            if (settlementId.HasValue)
            {
                var match = settlements.FirstOrDefault(item => item.ID == settlementId.Value);
                if (match != null)
                {
                    return match;
                }
            }
            if (tileId.HasValue)
            {
                var match = settlements.FirstOrDefault(item => item.Tile == tileId.Value);
                if (match != null)
                {
                    return match;
                }
            }
            return settlements.FirstOrDefault();
        }
    }

    public sealed class RimPlayerTestExtension : IRimApiExtension
    {
        public string ExtensionId => "rimplayer-test";
        public string ExtensionName => "RimPlayer Test Cleanup";
        public string Version => "1.0.0";

        public void RegisterServices(IServiceCollection services)
        {
        }

        public void RegisterEvents(IEventRegistry eventRegistry)
        {
        }

        public void RegisterEndpoints(IExtensionRouter router)
        {
            router.Get("/health", TestHealthEndpoints.Health);
            router.Post("/clear-raid", ClearRaidEndpoints.ClearRaid);
            router.Post("/injure", InjureEndpoints.Injure);
            router.Post("/fire", FireEndpoints.Ignite);
            router.Post("/extinguish-fire", FireEndpoints.Extinguish);
            router.Get("/fires", FireEndpoints.ListFires);
            router.Post("/food-deplete", FoodDepleteEndpoints.Deplete);
            router.Post("/clear-manhunters", ClearManhuntersEndpoints.Clear);
            router.Post("/set-temperature", TemperatureEndpoints.Set);
            router.Post("/clear-temperature", TemperatureEndpoints.Clear);
            router.Post("/create-power-fixture", PowerFixtureEndpoints.Create);
            router.Post("/destroy-power-fixture", PowerFixtureEndpoints.Destroy);
            router.Post("/create-temperature-shelter-fixture", TemperatureShelterFixtureEndpoints.Create);
            router.Post("/destroy-temperature-shelter-fixture", TemperatureShelterFixtureEndpoints.Destroy);
        }
    }

    internal static class TestHealthEndpoints
    {
        public static async Task Health(HttpListenerContext context)
        {
            await context.SendSuccess(new
            {
                extension = "rimplayer-test",
                status = "ok",
                capability =
                    "clear-raid,injure,fire,extinguish-fire,list-fires,food-deplete,clear-manhunters,set-temperature,clear-temperature,create-power-fixture,destroy-power-fixture,create-temperature-shelter-fixture,destroy-temperature-shelter-fixture",
                capabilities = new[]
                {
                    "clear-raid",
                    "injure",
                    "fire",
                    "extinguish-fire",
                    "list-fires",
                    "food-deplete",
                    "clear-manhunters",
                    "set-temperature",
                    "clear-temperature",
                    "create-power-fixture",
                    "destroy-power-fixture",
                    "create-temperature-shelter-fixture",
                    "destroy-temperature-shelter-fixture"
                }
            });
        }
    }

    internal static class ClearRaidEndpoints
    {
        public static async Task ClearRaid(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<ClearRaidRequest>();
                if (body == null)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "body required");
                    return;
                }
                var thingIds = body.pawn_thing_ids ?? new System.Collections.Generic.List<string>();
                var pawnIds = body.pawn_ids ?? new System.Collections.Generic.List<int>();
                var lordIds = body.lord_load_ids ?? new System.Collections.Generic.List<int>();
                if (thingIds.Count == 0 && pawnIds.Count == 0 && lordIds.Count == 0)
                {
                    await context.SendError(
                        HttpStatusCode.BadRequest,
                        "pawn_thing_ids, pawn_ids, or lord_load_ids required");
                    return;
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                var thingIdSet = new System.Collections.Generic.HashSet<string>(
                    thingIds.Where(id => !string.IsNullOrWhiteSpace(id)));
                var pawnIdSet = new System.Collections.Generic.HashSet<int>(pawnIds);
                var lordIdSet = new System.Collections.Generic.HashSet<int>(lordIds);

                // Expand lord members into tracked pawn ThingIDs.
                if (lordIdSet.Count > 0 && map.lordManager != null)
                {
                    foreach (var lord in map.lordManager.lords.ToList())
                    {
                        if (lord == null || !lordIdSet.Contains(lord.loadID))
                        {
                            continue;
                        }
                        foreach (var member in lord.ownedPawns.ToList())
                        {
                            if (member != null)
                            {
                                thingIdSet.Add(member.ThingID);
                                pawnIdSet.Add(member.thingIDNumber);
                            }
                        }
                    }
                }

                var destroyed = new System.Collections.Generic.List<object>();
                var skipped = new System.Collections.Generic.List<object>();
                foreach (var pawn in map.mapPawns.AllPawnsSpawned.ToList())
                {
                    if (pawn == null || pawn.Destroyed)
                    {
                        continue;
                    }
                    var match = thingIdSet.Contains(pawn.ThingID) || pawnIdSet.Contains(pawn.thingIDNumber);
                    if (!match)
                    {
                        continue;
                    }
                    if (pawn.Faction != null && pawn.Faction.IsPlayer)
                    {
                        skipped.Add(new { thing_id = pawn.ThingID, reason = "player_faction" });
                        continue;
                    }
                    if (pawn.Faction == null || !pawn.Faction.HostileTo(Faction.OfPlayer))
                    {
                        skipped.Add(new { thing_id = pawn.ThingID, reason = "not_hostile" });
                        continue;
                    }
                    try
                    {
                        var lord = pawn.GetLord();
                        if (lord != null)
                        {
                            lord.RemovePawn(pawn);
                        }
                        var thingId = pawn.ThingID;
                        var idNum = pawn.thingIDNumber;
                        pawn.Destroy(DestroyMode.Vanish);
                        destroyed.Add(new { thing_id = thingId, pawn_id = idNum });
                    }
                    catch (Exception destroyEx)
                    {
                        skipped.Add(new { thing_id = pawn.ThingID, reason = destroyEx.Message });
                    }
                }

                await context.SendSuccess(new
                {
                    destroyed_count = destroyed.Count,
                    destroyed,
                    skipped,
                    extension = "rimplayer-test"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] clear-raid failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    public sealed class ClearRaidRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("pawn_thing_ids")]
        public System.Collections.Generic.List<string> pawn_thing_ids { get; set; }

        [JsonProperty("pawn_ids")]
        public System.Collections.Generic.List<int> pawn_ids { get; set; }

        [JsonProperty("lord_load_ids")]
        public System.Collections.Generic.List<int> lord_load_ids { get; set; }
    }

    /// <summary>
    /// Qualification-only: apply one moderate non-lethal Cut to a colonist.
    /// Not registered on ActionExecutor. Logged as TEST_SCENARIO_SETUP by the Python harness.
    /// </summary>
    internal static class InjureEndpoints
    {
        // Moderate Cut on a limb: bleeds enough for medical detection without immediate downing.
        private const float CutDamage = 10f;

        public static async Task Injure(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<InjureRequest>();
                if (body == null || body.pawn_id <= 0)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "pawn_id required");
                    return;
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                Pawn pawn = null;
                foreach (var candidate in map.mapPawns.AllPawnsSpawned)
                {
                    if (candidate != null && candidate.thingIDNumber == body.pawn_id)
                    {
                        pawn = candidate;
                        break;
                    }
                }
                if (pawn == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "pawn not found");
                    return;
                }
                if (pawn.Faction == null || !pawn.Faction.IsPlayer)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "pawn must be player colonist");
                    return;
                }
                if (pawn.Dead || pawn.Destroyed)
                {
                    await context.SendError(HttpStatusCode.Conflict, "pawn dead");
                    return;
                }
                if (pawn.Downed)
                {
                    await context.SendError(HttpStatusCode.Conflict, "pawn already downed");
                    return;
                }

                var part = PickLimb(pawn);
                if (part == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no suitable body part");
                    return;
                }

                var beforeBleed = pawn.health.hediffSet.BleedRateTotal;
                var dinfo = new DamageInfo(
                    DamageDefOf.Cut,
                    CutDamage,
                    999f,
                    -1f,
                    null,
                    part);
                pawn.TakeDamage(dinfo);
                var afterBleed = pawn.health.hediffSet.BleedRateTotal;
                var bleeding = afterBleed > 0.0001f;

                if (!bleeding)
                {
                    await context.SendError(
                        HttpStatusCode.Conflict,
                        "injury applied but no bleeding; refuse lethal/missing-limb paths");
                    return;
                }
                if (pawn.Dead || pawn.Downed)
                {
                    await context.SendError(
                        HttpStatusCode.Conflict,
                        "injury downed or killed pawn; scenario requires non-lethal bleed");
                    return;
                }

                await context.SendSuccess(new
                {
                    pawn_id = pawn.thingIDNumber,
                    thing_id = pawn.ThingID,
                    part = part.def?.defName,
                    damage_def = DamageDefOf.Cut.defName,
                    damage = CutDamage,
                    bleed_rate_before = beforeBleed,
                    bleed_rate_after = afterBleed,
                    bleeding = bleeding,
                    downed = pawn.Downed,
                    dead = pawn.Dead,
                    extension = "rimplayer-test",
                    capability = "injure"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] injure failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static BodyPartRecord PickLimb(Pawn pawn)
        {
            var parts = pawn.health.hediffSet.GetNotMissingParts().ToList();
            BodyPartRecord Prefer(string marker)
            {
                return parts.FirstOrDefault(p =>
                    p?.def?.defName != null
                    && p.def.defName.IndexOf(marker, StringComparison.OrdinalIgnoreCase) >= 0);
            }
            return Prefer("Shoulder")
                   ?? Prefer("Arm")
                   ?? Prefer("Hand")
                   ?? Prefer("Leg")
                   ?? parts.FirstOrDefault(p => p != null && p.depth == BodyPartDepth.Outside)
                   ?? parts.FirstOrDefault();
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    public sealed class InjureRequest
    {
        [JsonProperty("pawn_id")]
        public int pawn_id { get; set; }

        [JsonProperty("map_id")]
        public int map_id { get; set; }
    }

    /// <summary>
    /// Qualification-only: start one small Fire at a standable cell.
    /// Not registered on ActionExecutor. Logged as TEST_SCENARIO_SETUP by the Python harness.
    /// </summary>
    internal static class FireEndpoints
    {
        private const float DefaultFireSize = 0.5f;
        private const float MaxFireSize = 1.0f;

        public static async Task Ignite(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<FireIgniteRequest>();
                if (body == null)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "body required");
                    return;
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }
                var cell = new IntVec3(body.x, 0, body.z);
                if (!cell.InBounds(map))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "cell out of bounds");
                    return;
                }
                if (!cell.Standable(map))
                {
                    await context.SendError(HttpStatusCode.Conflict, "cell not standable");
                    return;
                }
                if (cell.GetFirstPawn(map) != null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "cell occupied by pawn");
                    return;
                }

                var size = body.size > 0.01f ? Math.Min(body.size, MaxFireSize) : DefaultFireSize;
                var before = CountFiresAt(map, cell);
                var started = FireUtility.TryStartFireIn(cell, map, size, null);
                if (!started)
                {
                    var fireThing = ThingMaker.MakeThing(ThingDefOf.Fire);
                    var fire = fireThing as Fire;
                    if (fire == null)
                    {
                        await context.SendError(HttpStatusCode.InternalServerError, "Fire thing missing");
                        return;
                    }
                    fire.fireSize = size;
                    GenSpawn.Spawn(fire, cell, map, WipeMode.Vanish);
                    started = true;
                }
                var after = CountFiresAt(map, cell);
                if (after <= 0)
                {
                    await context.SendError(HttpStatusCode.Conflict, "fire did not appear at cell");
                    return;
                }

                // RimWorld Alert_Fire only reports fires inside Home. Fresh colonies often have
                // an empty Home area, so mark a small rect around the ignite cell for observability.
                var homeMarked = EnsureHomeAround(map, cell, radius: 2);

                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    x = cell.x,
                    z = cell.z,
                    size = size,
                    fires_at_cell_before = before,
                    fires_at_cell_after = after,
                    started = started,
                    home_marked = homeMarked,
                    extension = "rimplayer-test",
                    capability = "fire"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] fire ignite failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        public static async Task Extinguish(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<FireExtinguishRequest>();
                if (body == null)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "body required");
                    return;
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }
                var cell = new IntVec3(body.x, 0, body.z);
                if (!cell.InBounds(map))
                {
                    await context.SendError(HttpStatusCode.BadRequest, "cell out of bounds");
                    return;
                }

                var destroyed = 0;
                foreach (var thing in map.thingGrid.ThingsListAt(cell).ToList())
                {
                    if (thing is Fire fire && !fire.Destroyed)
                    {
                        fire.Destroy(DestroyMode.Vanish);
                        destroyed++;
                    }
                }

                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    x = cell.x,
                    z = cell.z,
                    destroyed_count = destroyed,
                    fires_remaining_at_cell = CountFiresAt(map, cell),
                    extension = "rimplayer-test",
                    capability = "extinguish-fire"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] extinguish-fire failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        public static async Task ListFires(HttpListenerContext context)
        {
            try
            {
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var mapId = 0;
                var raw = context.Request.QueryString["map_id"];
                if (!string.IsNullOrWhiteSpace(raw))
                {
                    int.TryParse(raw, out mapId);
                }
                var map = ResolveMap(mapId);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }
                var fires = new System.Collections.Generic.List<object>();
                foreach (var thing in map.listerThings.ThingsOfDef(ThingDefOf.Fire))
                {
                    if (thing is Fire fire && !fire.Destroyed)
                    {
                        fires.Add(new
                        {
                            thing_id = fire.ThingID,
                            x = fire.Position.x,
                            z = fire.Position.z,
                            size = fire.fireSize
                        });
                    }
                }
                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    fire_count = fires.Count,
                    fires,
                    extension = "rimplayer-test",
                    capability = "list-fires"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] list fires failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static int EnsureHomeAround(Map map, IntVec3 center, int radius)
        {
            var home = map.areaManager?.Home;
            if (home == null)
            {
                return 0;
            }
            var marked = 0;
            for (var dx = -radius; dx <= radius; dx++)
            {
                for (var dz = -radius; dz <= radius; dz++)
                {
                    var cell = new IntVec3(center.x + dx, 0, center.z + dz);
                    if (!cell.InBounds(map))
                    {
                        continue;
                    }
                    if (!home[cell])
                    {
                        home[cell] = true;
                        marked++;
                    }
                }
            }
            return marked;
        }

        private static int CountFiresAt(Map map, IntVec3 cell)
        {
            var count = 0;
            foreach (var thing in map.thingGrid.ThingsListAt(cell))
            {
                if (thing is Fire)
                {
                    count++;
                }
            }
            return count;
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    public sealed class FireIgniteRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("x")]
        public int x { get; set; }

        [JsonProperty("z")]
        public int z { get; set; }

        [JsonProperty("size")]
        public float size { get; set; }
    }

    public sealed class FireExtinguishRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("x")]
        public int x { get; set; }

        [JsonProperty("z")]
        public int z { get; set; }
    }

    public sealed class FactionNameRequest
    {
        [JsonProperty("name")]
        public string name { get; set; }
    }

    public sealed class SettlementNameRequest
    {
        [JsonProperty("settlement_id")]
        public int? settlement_id { get; set; }

        [JsonProperty("tile_id")]
        public int? tile_id { get; set; }

        [JsonProperty("name")]
        public string name { get; set; }
    }

    public sealed class FactionAndSettlementNameRequest
    {
        [JsonProperty("faction_name")]
        public string faction_name { get; set; }

        [JsonProperty("settlement_id")]
        public int? settlement_id { get; set; }

        [JsonProperty("tile_id")]
        public int? tile_id { get; set; }

        [JsonProperty("settlement_name")]
        public string settlement_name { get; set; }
    }

    /// <summary>
    /// Qualification temperature override. Harmony postfix on OutdoorTemp makes
    /// GET /api/v1/map/weather report the forced value.
    /// </summary>
    internal static class TemperatureOverride
    {
        private static readonly Dictionary<int, float> ByMapId = new Dictionary<int, float>();

        public static void Set(Map map, float celsius)
        {
            if (map == null)
            {
                return;
            }
            ByMapId[map.uniqueID] = celsius;
        }

        public static void Clear(Map map)
        {
            if (map == null)
            {
                return;
            }
            ByMapId.Remove(map.uniqueID);
        }

        public static bool TryGet(Map map, out float celsius)
        {
            celsius = 0f;
            if (map == null)
            {
                return false;
            }
            return ByMapId.TryGetValue(map.uniqueID, out celsius);
        }
    }

    internal static class OutdoorTempOverridePatch
    {
        public static void Postfix(MapTemperature __instance, ref float __result)
        {
            try
            {
                if (Find.Maps == null || __instance == null)
                {
                    return;
                }
                foreach (var map in Find.Maps)
                {
                    if (map == null || map.mapTemperature != __instance)
                    {
                        continue;
                    }
                    if (TemperatureOverride.TryGet(map, out var forced))
                    {
                        __result = forced;
                    }
                    break;
                }
            }
            catch
            {
                // never break weather reads
            }
        }
    }

    internal static class FoodDepleteEndpoints
    {
        public static async Task Deplete(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<FoodDepleteRequest>();
                if (body == null)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "body required");
                    return;
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                var hunger = body.hunger_level;
                if (hunger < 0.25f)
                {
                    hunger = 0.25f;
                }
                if (hunger > 0.45f)
                {
                    hunger = 0.45f;
                }

                var mealsRemoved = 0;
                var stacksTouched = 0;
                if (body.remove_meals)
                {
                    foreach (var thing in map.listerThings.AllThings.ToList())
                    {
                        if (thing == null || thing.Destroyed || thing.def == null)
                        {
                            continue;
                        }
                        var defName = thing.def.defName ?? "";
                        var isMeal = defName.IndexOf("Meal", StringComparison.OrdinalIgnoreCase) >= 0
                                     && defName.IndexOf("Raw", StringComparison.OrdinalIgnoreCase) < 0;
                        if (!isMeal)
                        {
                            continue;
                        }
                        if (body.keep_raw
                            && defName.IndexOf("Raw", StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            continue;
                        }
                        stacksTouched++;
                        mealsRemoved += Math.Max(thing.stackCount, 1);
                        thing.Destroy(DestroyMode.Vanish);
                    }
                }

                var hungerNudged = 0;
                foreach (var pawn in map.mapPawns.FreeColonistsSpawned.ToList())
                {
                    if (pawn?.needs?.food == null || pawn.Dead || pawn.Destroyed)
                    {
                        continue;
                    }
                    pawn.needs.food.CurLevel = hunger;
                    hungerNudged++;
                }

                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    meals_removed_count = mealsRemoved,
                    meal_stacks_touched = stacksTouched,
                    hunger_level = hunger,
                    hunger_nudged_colonists = hungerNudged,
                    remove_meals = body.remove_meals,
                    keep_raw = body.keep_raw,
                    extension = "rimplayer-test",
                    capability = "food-deplete"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] food-deplete failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    public sealed class FoodDepleteRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("remove_meals")]
        public bool remove_meals { get; set; } = true;

        [JsonProperty("keep_raw")]
        public bool keep_raw { get; set; } = true;

        [JsonProperty("hunger_level")]
        public float hunger_level { get; set; } = 0.35f;
    }

    internal static class ClearManhuntersEndpoints
    {
        public static async Task Clear(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<ClearManhuntersRequest>();
                if (body == null)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "body required");
                    return;
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                var thingIds = body.pawn_thing_ids ?? new List<string>();
                var pawnIds = body.pawn_ids ?? new List<int>();
                var thingIdSet = new HashSet<string>(
                    thingIds.Where(id => !string.IsNullOrWhiteSpace(id)));
                var pawnIdSet = new HashSet<int>(pawnIds);
                var filterById = thingIdSet.Count > 0 || pawnIdSet.Count > 0;

                var destroyed = new List<object>();
                var skipped = new List<object>();
                foreach (var pawn in map.mapPawns.AllPawnsSpawned.ToList())
                {
                    if (pawn == null || pawn.Destroyed)
                    {
                        continue;
                    }
                    if (pawn.Faction != null && pawn.Faction.IsPlayer)
                    {
                        skipped.Add(new { thing_id = pawn.ThingID, reason = "player" });
                        continue;
                    }
                    if (!IsManhunter(pawn))
                    {
                        continue;
                    }
                    if (filterById
                        && !thingIdSet.Contains(pawn.ThingID)
                        && !pawnIdSet.Contains(pawn.thingIDNumber))
                    {
                        continue;
                    }
                    destroyed.Add(new
                    {
                        thing_id = pawn.ThingID,
                        pawn_id = pawn.thingIDNumber,
                        def = pawn.def?.defName,
                        mental_state = pawn.MentalStateDef?.defName
                    });
                    pawn.Destroy(DestroyMode.Vanish);
                }

                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    destroyed_count = destroyed.Count,
                    destroyed,
                    skipped_count = skipped.Count,
                    skipped,
                    extension = "rimplayer-test",
                    capability = "clear-manhunters"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] clear-manhunters failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static bool IsManhunter(Pawn pawn)
        {
            var state = pawn.MentalStateDef;
            if (state == null)
            {
                return false;
            }
            if (state == MentalStateDefOf.Manhunter || state == MentalStateDefOf.ManhunterPermanent)
            {
                return true;
            }
            var name = state.defName ?? "";
            return name.IndexOf("Manhunter", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    public sealed class ClearManhuntersRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("pawn_thing_ids")]
        public List<string> pawn_thing_ids { get; set; }

        [JsonProperty("pawn_ids")]
        public List<int> pawn_ids { get; set; }
    }

    internal static class TemperatureEndpoints
    {
        public static async Task Set(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<SetTemperatureRequestBody>();
                if (body == null)
                {
                    await context.SendError(HttpStatusCode.BadRequest, "body required");
                    return;
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }
                var mode = (body.mode ?? "heat").Trim().ToLowerInvariant();
                float temp = body.temperature_c;
                if (mode == "clear")
                {
                    TemperatureOverride.Clear(map);
                    temp = map.mapTemperature != null ? map.mapTemperature.OutdoorTemp : 21f;
                }
                else
                {
                    if (mode == "heat" && temp < 50f)
                    {
                        temp = 55f;
                    }
                    if (mode == "cold" && temp > -10f)
                    {
                        temp = -15f;
                    }
                    TemperatureOverride.Set(map, temp);
                }

                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    temperature_c = temp,
                    mode,
                    outdoor_temp = map.mapTemperature?.OutdoorTemp,
                    extension = "rimplayer-test",
                    capability = "set-temperature"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] set-temperature failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        public static async Task Clear(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<ClearTemperatureRequestBody>();
                if (body == null)
                {
                    body = new ClearTemperatureRequestBody();
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }
                TemperatureOverride.Clear(map);
                var ambient = body.temperature_c > -100f ? body.temperature_c : 21f;
                // Optional soft restore: leave natural outdoor after clear.
                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    cleared = true,
                    ambient_hint_c = ambient,
                    outdoor_temp = map.mapTemperature?.OutdoorTemp,
                    extension = "rimplayer-test",
                    capability = "clear-temperature"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] clear-temperature failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    public sealed class SetTemperatureRequestBody
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("temperature_c")]
        public float temperature_c { get; set; }

        [JsonProperty("mode")]
        public string mode { get; set; }
    }

    public sealed class ClearTemperatureRequestBody
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("temperature_c")]
        public float temperature_c { get; set; } = 21f;

        [JsonProperty("mode")]
        public string mode { get; set; } = "clear";
    }

    /// <summary>
    /// Qualification-only: spawn one tiny flickable generator + adjacent powered lamp.
    /// Not registered on ActionExecutor. Logged as TEST_SCENARIO_SETUP by the Python harness.
    /// </summary>
    internal static class PowerFixtureEndpoints
    {
        private static readonly HashSet<int> TrackedThingIds = new HashSet<int>();

        public static async Task Create(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<PowerFixtureCreateRequest>();
                if (body == null)
                {
                    body = new PowerFixtureCreateRequest();
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                // Prefer flickable fuel generators: SetBuildingPower cannot cut Vanometric.
                // POWER_SOURCE and OUTAGE_INJECTION_TARGET must both be this fixture when
                // the map has no natural controllable source.
                var sourceDef = DefDatabase<ThingDef>.GetNamedSilentFail("WoodFiredGenerator")
                                ?? DefDatabase<ThingDef>.GetNamedSilentFail("ChemfuelPoweredGenerator")
                                ?? DefDatabase<ThingDef>.GetNamedSilentFail("VanometricPowerCell");
                var consumerDef = DefDatabase<ThingDef>.GetNamedSilentFail("StandingLamp")
                                  ?? DefDatabase<ThingDef>.GetNamedSilentFail("WallLamp");
                if (sourceDef == null || consumerDef == null)
                {
                    await context.SendError(
                        HttpStatusCode.Conflict,
                        "WoodFiredGenerator/ChemfuelPoweredGenerator/StandingLamp defs missing");
                    return;
                }

                if (!TryFindAdjacentPair(map, sourceDef, consumerDef, out var sourceCell, out var consumerCell))
                {
                    await context.SendError(
                        HttpStatusCode.Conflict,
                        "no clear adjacent cells for power fixture");
                    return;
                }

                var faction = Faction.OfPlayer;
                var sourceThing = ThingMaker.MakeThing(sourceDef);
                if (sourceThing.def.CanHaveFaction)
                {
                    sourceThing.SetFaction(faction);
                }
                GenSpawn.Spawn(sourceThing, sourceCell, map, Rot4.North, WipeMode.Vanish);

                var consumerThing = ThingMaker.MakeThing(consumerDef);
                if (consumerThing.def.CanHaveFaction)
                {
                    consumerThing.SetFaction(faction);
                }
                GenSpawn.Spawn(consumerThing, consumerCell, map, Rot4.North, WipeMode.Vanish);

                ForcePowerNetSettle(map, sourceThing, consumerThing);

                var sourcePower = sourceThing.TryGetComp<CompPowerTrader>();
                var consumerPower = consumerThing.TryGetComp<CompPowerTrader>();
                var sourceOn = sourcePower != null && sourcePower.PowerOn;
                var consumerOn = consumerPower != null && consumerPower.PowerOn;

                if (!consumerOn && consumerPower != null && consumerPower.PowerNet != null && sourceOn)
                {
                    // Same-frame spawn: net exists with surplus but trader PowerOn may lag one tick.
                    consumerPower.PowerOn = true;
                    consumerOn = consumerPower.PowerOn;
                }

                if (!consumerOn)
                {
                    ForcePowerNetSettle(map, sourceThing, consumerThing);
                    sourceOn = sourcePower != null && sourcePower.PowerOn;
                    consumerOn = consumerPower != null && consumerPower.PowerOn;
                    if (!consumerOn && consumerPower != null && consumerPower.PowerNet != null && sourceOn)
                    {
                        consumerPower.PowerOn = true;
                        consumerOn = consumerPower.PowerOn;
                    }
                }

                if (!consumerOn)
                {
                    var detail = DescribePowerState(sourceThing, consumerThing);
                    TryDestroy(sourceThing);
                    TryDestroy(consumerThing);
                    await context.SendError(
                        HttpStatusCode.Conflict,
                        "fixture spawned but consumer not powered: " + detail);
                    return;
                }

                TrackedThingIds.Add(sourceThing.thingIDNumber);
                TrackedThingIds.Add(consumerThing.thingIDNumber);

                var sourceFlickable = sourceThing.TryGetComp<CompFlickable>() != null;
                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    source_building_id = sourceThing.thingIDNumber,
                    source_def_name = sourceDef.defName,
                    source_power_on = sourceOn,
                    source_flickable = sourceFlickable,
                    outage_injection_target = sourceFlickable,
                    consumer_building_id = consumerThing.thingIDNumber,
                    consumer_def_name = consumerDef.defName,
                    consumer_powered = consumerOn,
                    consumer_power_on = consumerOn,
                    source_x = sourceCell.x,
                    source_z = sourceCell.z,
                    consumer_x = consumerCell.x,
                    consumer_z = consumerCell.z,
                    extension = "rimplayer-test",
                    capability = "create-power-fixture"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] create-power-fixture failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        public static async Task Destroy(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<PowerFixtureDestroyRequest>();
                if (body == null)
                {
                    body = new PowerFixtureDestroyRequest();
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                var targets = new HashSet<int>(TrackedThingIds);
                if (body.source_building_id > 0)
                {
                    targets.Add(body.source_building_id);
                }
                if (body.consumer_building_id > 0)
                {
                    targets.Add(body.consumer_building_id);
                }

                var destroyed = new List<object>();
                var skipped = new List<object>();
                foreach (var thing in map.listerThings.AllThings.ToList())
                {
                    if (thing == null || thing.Destroyed)
                    {
                        continue;
                    }
                    if (!targets.Contains(thing.thingIDNumber))
                    {
                        continue;
                    }
                    var id = thing.thingIDNumber;
                    var def = thing.def?.defName;
                    try
                    {
                        thing.Destroy(DestroyMode.Vanish);
                        destroyed.Add(new { building_id = id, def_name = def });
                        TrackedThingIds.Remove(id);
                    }
                    catch (Exception destroyEx)
                    {
                        skipped.Add(new { building_id = id, reason = destroyEx.Message });
                    }
                }

                // Drop stale tracked ids even if already gone (baseline reload).
                TrackedThingIds.RemoveWhere(id =>
                    !map.listerThings.AllThings.Any(t => t != null && t.thingIDNumber == id));

                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    destroyed_count = destroyed.Count,
                    destroyed,
                    skipped_count = skipped.Count,
                    skipped,
                    extension = "rimplayer-test",
                    capability = "destroy-power-fixture"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] destroy-power-fixture failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static bool TryFindAdjacentPair(
            Map map,
            ThingDef sourceDef,
            ThingDef consumerDef,
            out IntVec3 sourceCell,
            out IntVec3 consumerCell)
        {
            sourceCell = IntVec3.Invalid;
            consumerCell = IntVec3.Invalid;
            var center = map.Center;
            var colonist = map.mapPawns.FreeColonistsSpawned.FirstOrDefault();
            if (colonist != null)
            {
                center = colonist.Position;
            }

            for (var radius = 2; radius <= 24; radius++)
            {
                for (var dx = -radius; dx <= radius; dx++)
                {
                    for (var dz = -radius; dz <= radius; dz++)
                    {
                        if (Math.Max(Math.Abs(dx), Math.Abs(dz)) != radius)
                        {
                            continue;
                        }
                        var a = new IntVec3(center.x + dx, 0, center.z + dz);
                        if (!FootprintClearFor(map, a, Rot4.North, sourceDef))
                        {
                            continue;
                        }
                        var sourceRect = GenAdj.OccupiedRect(a, Rot4.North, sourceDef.Size);
                        foreach (var edge in sourceRect.EdgeCells)
                        {
                            foreach (var dir in GenAdj.CardinalDirections)
                            {
                                var b = edge + dir;
                                if (sourceRect.Contains(b))
                                {
                                    continue;
                                }
                                if (!FootprintClearFor(map, b, Rot4.North, consumerDef))
                                {
                                    continue;
                                }
                                sourceCell = a;
                                consumerCell = b;
                                return true;
                            }
                        }
                    }
                }
            }
            return false;
        }

        private static bool FootprintClearFor(Map map, IntVec3 cell, Rot4 rot, ThingDef def)
        {
            if (!GenConstruct.CanPlaceBlueprintAt(def, cell, rot, map).Accepted)
            {
                // Fall through to per-cell emptiness if blueprint soft-fails.
                foreach (var c in GenAdj.OccupiedRect(cell, rot, def.Size))
                {
                    if (!CellEmptyEnough(map, c))
                    {
                        return false;
                    }
                }
                return true;
            }
            foreach (var c in GenAdj.OccupiedRect(cell, rot, def.Size))
            {
                if (!c.InBounds(map) || !c.Standable(map) || c.GetFirstPawn(map) != null)
                {
                    return false;
                }
            }
            return true;
        }

        private static bool CellEmptyEnough(Map map, IntVec3 cell)
        {
            if (!cell.InBounds(map) || !cell.Standable(map))
            {
                return false;
            }
            if (cell.GetFirstPawn(map) != null)
            {
                return false;
            }
            if (cell.GetEdifice(map) != null)
            {
                return false;
            }
            foreach (var thing in map.thingGrid.ThingsListAtFast(cell))
            {
                if (thing == null || thing.def == null)
                {
                    continue;
                }
                if (thing.def.category == ThingCategory.Building
                    || thing.def.category == ThingCategory.Item
                    || thing.def.category == ThingCategory.Pawn)
                {
                    return false;
                }
            }
            return true;
        }

        private static bool CellClearFor(Map map, IntVec3 cell, ThingDef def)
        {
            return FootprintClearFor(map, cell, Rot4.North, def);
        }

        private static void EnsurePoweredOn(Thing thing)
        {
            var flickable = thing.TryGetComp<CompFlickable>();
            if (flickable != null && !flickable.SwitchIsOn)
            {
                flickable.SwitchIsOn = true;
            }
        }

        private static void RefuelIfNeeded(Thing thing)
        {
            var refuelable = thing.TryGetComp<CompRefuelable>();
            if (refuelable == null)
            {
                return;
            }
            var capacity = refuelable.Props.fuelCapacity;
            if (capacity <= 0f)
            {
                return;
            }
            var need = capacity - refuelable.Fuel;
            if (need > 0.01f)
            {
                refuelable.Refuel(need);
            }
        }

        private static void ForcePowerNetSettle(Map map, Thing sourceThing, Thing consumerThing)
        {
            var srcPower = sourceThing.TryGetComp<CompPower>();
            var consPower = consumerThing.TryGetComp<CompPower>();
            for (var i = 0; i < 4; i++)
            {
                EnsurePoweredOn(sourceThing);
                RefuelIfNeeded(sourceThing);
                EnsurePoweredOn(consumerThing);
                try
                {
                    if (srcPower != null)
                    {
                        map.powerNetManager.Notify_TransmitterSpawned(srcPower);
                    }
                    if (consPower != null)
                    {
                        map.powerNetManager.Notify_ConnectorWantsConnect(consPower);
                    }
                }
                catch
                {
                    // best-effort across RW builds
                }
                map.powerNetManager?.UpdatePowerNetsAndConnections_First();
            }
        }

        private static string DescribePowerState(Thing sourceThing, Thing consumerThing)
        {
            var src = sourceThing.TryGetComp<CompPowerTrader>();
            var cons = consumerThing.TryGetComp<CompPowerTrader>();
            var fuel = sourceThing.TryGetComp<CompRefuelable>();
            var srcFlick = sourceThing.TryGetComp<CompFlickable>();
            var consFlick = consumerThing.TryGetComp<CompFlickable>();
            return string.Format(
                "source={0} srcOn={1} srcOut={2} fuel={3}/{4} srcFlick={5} consumer={6} consOn={7} consWanted={8} consFlick={9} srcNet={10} consNet={11}",
                sourceThing.def?.defName,
                src != null && src.PowerOn,
                src?.PowerOutput,
                fuel?.Fuel,
                fuel?.Props?.fuelCapacity,
                srcFlick?.SwitchIsOn,
                consumerThing.def?.defName,
                cons != null && cons.PowerOn,
                cons?.Props?.PowerConsumption,
                consFlick?.SwitchIsOn,
                src?.PowerNet != null,
                cons?.PowerNet != null);
        }

        private static void TryDestroy(Thing thing)
        {
            if (thing == null || thing.Destroyed)
            {
                return;
            }
            try
            {
                thing.Destroy(DestroyMode.Vanish);
            }
            catch
            {
                // best-effort rollback
            }
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    internal static class TemperatureShelterFixtureEndpoints
    {
        private static readonly HashSet<int> TrackedThingIds = new HashSet<int>();
        private static readonly List<IntVec3> TrackedRoofCells = new List<IntVec3>();
        private const int ShelterHalf = 2; // 5x5 footprint, 3x3 interior

        public static async Task Create(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<TemperatureShelterFixtureCreateRequest>();
                if (body == null)
                {
                    body = new TemperatureShelterFixtureCreateRequest();
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                var bedDef = DefDatabase<ThingDef>.GetNamedSilentFail("Bed")
                             ?? DefDatabase<ThingDef>.GetNamedSilentFail("SleepingSpot")
                             ?? DefDatabase<ThingDef>.GetNamedSilentFail("Bedroll");
                var wallDef = ThingDefOf.Wall
                              ?? DefDatabase<ThingDef>.GetNamedSilentFail("Wall");
                var doorDef = ThingDefOf.Door
                              ?? DefDatabase<ThingDef>.GetNamedSilentFail("Door");
                var stuff = ThingDefOf.WoodLog
                            ?? DefDatabase<ThingDef>.GetNamedSilentFail("WoodLog")
                            ?? DefDatabase<ThingDef>.GetNamedSilentFail("Steel");
                if (bedDef == null || wallDef == null || stuff == null)
                {
                    await context.SendError(
                        HttpStatusCode.Conflict,
                        "Bed/Wall/WoodLog defs missing for temperature shelter fixture");
                    return;
                }

                // Bare outdoor beds track OutdoorTemp after set-temperature, so production
                // correctly scores them as same-temp (TEMP_SAFETY_BLOCKED). Spawn a small
                // roofed enclosure so indoor °C stays cooler than forced outdoor heat.
                if (!TryFindClearShelterAnchor(map, out var bedCell))
                {
                    await context.SendError(
                        HttpStatusCode.Conflict,
                        "no clear 5x5 footprint for temperature shelter fixture");
                    return;
                }

                var faction = Faction.OfPlayer;
                var spawned = new List<Thing>();
                var roofCells = new List<IntVec3>();
                try
                {
                    for (var dx = -ShelterHalf; dx <= ShelterHalf; dx++)
                    {
                        for (var dz = -ShelterHalf; dz <= ShelterHalf; dz++)
                        {
                            var cell = new IntVec3(bedCell.x + dx, 0, bedCell.z + dz);
                            var onPerimeter = Math.Abs(dx) == ShelterHalf || Math.Abs(dz) == ShelterHalf;
                            var isDoor = doorDef != null && dx == 0 && dz == -ShelterHalf;
                            if (onPerimeter)
                            {
                                Thing edge;
                                if (isDoor)
                                {
                                    edge = ThingMaker.MakeThing(doorDef, stuff);
                                }
                                else
                                {
                                    edge = ThingMaker.MakeThing(wallDef, stuff);
                                }
                                if (edge.def.CanHaveFaction)
                                {
                                    edge.SetFaction(faction);
                                }
                                GenSpawn.Spawn(edge, cell, map, Rot4.North, WipeMode.Vanish);
                                spawned.Add(edge);
                                TrackedThingIds.Add(edge.thingIDNumber);
                            }
                            map.roofGrid.SetRoof(cell, RoofDefOf.RoofConstructed);
                            roofCells.Add(cell);
                            TrackedRoofCells.Add(cell);
                        }
                    }

                    var bedThing = ThingMaker.MakeThing(bedDef);
                    if (bedThing.def.CanHaveFaction)
                    {
                        bedThing.SetFaction(faction);
                    }
                    GenSpawn.Spawn(bedThing, bedCell, map, Rot4.North, WipeMode.Vanish);
                    spawned.Add(bedThing);
                    TrackedThingIds.Add(bedThing.thingIDNumber);

                    var reachable = true;
                    try
                    {
                        var colonist = map.mapPawns.FreeColonistsSpawned.FirstOrDefault();
                        if (colonist != null)
                        {
                            reachable = map.reachability.CanReach(
                                colonist.Position,
                                bedCell,
                                PathEndMode.OnCell,
                                TraverseParms.For(TraverseMode.PassDoors));
                        }
                    }
                    catch
                    {
                        reachable = true;
                    }

                    if (!reachable)
                    {
                        RollbackShelter(map, spawned, roofCells);
                        await context.SendError(
                            HttpStatusCode.Conflict,
                            "shelter fixture cell not reachable from colonists");
                        return;
                    }

                    float? roomTemp = null;
                    var openRoof = 0;
                    var cellsCount = 0;
                    try
                    {
                        var room = bedCell.GetRoom(map);
                        if (room != null)
                        {
                            roomTemp = room.Temperature;
                            openRoof = room.OpenRoofCount;
                            cellsCount = room.CellCount;
                        }
                    }
                    catch
                    {
                        roomTemp = null;
                    }

                    await context.SendSuccess(new
                    {
                        map_id = map.uniqueID,
                        bed_building_id = bedThing.thingIDNumber,
                        bed_def_name = bedDef.defName,
                        safe_x = bedCell.x,
                        safe_z = bedCell.z,
                        reachable = true,
                        enclosed = true,
                        roofed = openRoof == 0 && cellsCount > 0,
                        open_roof_count = openRoof,
                        cells_count = cellsCount,
                        room_temperature_c = roomTemp,
                        extension = "rimplayer-test",
                        capability = "create-temperature-shelter-fixture"
                    });
                }
                catch (Exception spawnEx)
                {
                    RollbackShelter(map, spawned, roofCells);
                    throw spawnEx;
                }
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] create-temperature-shelter-fixture failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        public static async Task Destroy(HttpListenerContext context)
        {
            try
            {
                var body = await context.Request.ReadBodyAsync<TemperatureShelterFixtureDestroyRequest>();
                if (body == null)
                {
                    body = new TemperatureShelterFixtureDestroyRequest();
                }
                if (Current.Game == null || Find.CurrentMap == null)
                {
                    await context.SendError(HttpStatusCode.Conflict, "no playable map");
                    return;
                }
                var map = ResolveMap(body.map_id);
                if (map == null)
                {
                    await context.SendError(HttpStatusCode.NotFound, "map not found");
                    return;
                }

                var targets = new HashSet<int>(TrackedThingIds);
                if (body.bed_building_id > 0)
                {
                    targets.Add(body.bed_building_id);
                }

                var destroyed = new List<object>();
                var skipped = new List<object>();
                foreach (var thing in map.listerThings.AllThings.ToList())
                {
                    if (thing == null || thing.Destroyed)
                    {
                        continue;
                    }
                    if (!targets.Contains(thing.thingIDNumber))
                    {
                        continue;
                    }
                    var id = thing.thingIDNumber;
                    var def = thing.def?.defName;
                    try
                    {
                        thing.Destroy(DestroyMode.Vanish);
                        destroyed.Add(new { building_id = id, def_name = def });
                        TrackedThingIds.Remove(id);
                    }
                    catch (Exception destroyEx)
                    {
                        skipped.Add(new { building_id = id, reason = destroyEx.Message });
                    }
                }

                var roofsCleared = 0;
                foreach (var cell in TrackedRoofCells.ToList())
                {
                    try
                    {
                        if (cell.InBounds(map) && map.roofGrid.Roofed(cell))
                        {
                            map.roofGrid.SetRoof(cell, null);
                            roofsCleared++;
                        }
                    }
                    catch
                    {
                        // best-effort
                    }
                }
                TrackedRoofCells.Clear();

                TrackedThingIds.RemoveWhere(id =>
                    !map.listerThings.AllThings.Any(t => t != null && t.thingIDNumber == id));

                await context.SendSuccess(new
                {
                    map_id = map.uniqueID,
                    destroyed_count = destroyed.Count,
                    destroyed,
                    roofs_cleared = roofsCleared,
                    skipped_count = skipped.Count,
                    skipped,
                    extension = "rimplayer-test",
                    capability = "destroy-temperature-shelter-fixture"
                });
            }
            catch (Exception ex)
            {
                Log.Error($"[RimPlayerBridge] destroy-temperature-shelter-fixture failed: {ex}");
                await context.SendError(HttpStatusCode.InternalServerError, ex.Message);
            }
        }

        private static void RollbackShelter(Map map, List<Thing> spawned, List<IntVec3> roofCells)
        {
            foreach (var thing in spawned)
            {
                if (thing != null)
                {
                    TrackedThingIds.Remove(thing.thingIDNumber);
                    TryDestroy(thing);
                }
            }
            foreach (var cell in roofCells)
            {
                TrackedRoofCells.Remove(cell);
                try
                {
                    if (cell.InBounds(map))
                    {
                        map.roofGrid.SetRoof(cell, null);
                    }
                }
                catch
                {
                    // best-effort
                }
            }
        }

        private static bool TryFindClearShelterAnchor(Map map, out IntVec3 bedCell)
        {
            bedCell = IntVec3.Invalid;
            var center = map.Center;
            var colonist = map.mapPawns.FreeColonistsSpawned.FirstOrDefault();
            if (colonist != null)
            {
                center = colonist.Position;
            }

            for (var radius = 4; radius <= 30; radius++)
            {
                for (var dx = -radius; dx <= radius; dx++)
                {
                    for (var dz = -radius; dz <= radius; dz++)
                    {
                        if (Math.Max(Math.Abs(dx), Math.Abs(dz)) != radius)
                        {
                            continue;
                        }
                        var anchor = new IntVec3(center.x + dx, 0, center.z + dz);
                        if (!ShelterFootprintClear(map, anchor))
                        {
                            continue;
                        }
                        bedCell = anchor;
                        return true;
                    }
                }
            }
            return false;
        }

        private static bool ShelterFootprintClear(Map map, IntVec3 bedCell)
        {
            for (var dx = -ShelterHalf; dx <= ShelterHalf; dx++)
            {
                for (var dz = -ShelterHalf; dz <= ShelterHalf; dz++)
                {
                    var cell = new IntVec3(bedCell.x + dx, 0, bedCell.z + dz);
                    if (!cell.InBounds(map) || !cell.Standable(map) || cell.GetFirstPawn(map) != null)
                    {
                        return false;
                    }
                    if (cell.GetEdifice(map) != null)
                    {
                        return false;
                    }
                }
            }
            return true;
        }

        private static void TryDestroy(Thing thing)
        {
            if (thing == null || thing.Destroyed)
            {
                return;
            }
            try
            {
                thing.Destroy(DestroyMode.Vanish);
            }
            catch
            {
                // best-effort rollback
            }
        }

        private static Map ResolveMap(int mapId)
        {
            if (mapId <= 0)
            {
                return Find.CurrentMap;
            }
            foreach (var map in Find.Maps)
            {
                if (map != null && map.uniqueID == mapId)
                {
                    return map;
                }
            }
            return Find.CurrentMap;
        }
    }

    public sealed class PowerFixtureCreateRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }
    }

    public sealed class PowerFixtureDestroyRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("source_building_id")]
        public int source_building_id { get; set; }

        [JsonProperty("consumer_building_id")]
        public int consumer_building_id { get; set; }
    }

    public sealed class TemperatureShelterFixtureCreateRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }
    }

    public sealed class TemperatureShelterFixtureDestroyRequest
    {
        [JsonProperty("map_id")]
        public int map_id { get; set; }

        [JsonProperty("bed_building_id")]
        public int bed_building_id { get; set; }
    }
}
