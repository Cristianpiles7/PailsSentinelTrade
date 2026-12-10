//+------------------------------------------------------------------+
//| LAB_HuecoApertura.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: el hueco (gap) de la apertura de Nueva York en acciones e indices
//| tiene continuidad (InpModo = 1, "sigue") o tiende a cerrarse (InpModo = -1, "rellena")
//| segun su tamano. Se decide al cierre de la primera vela M15 de la sesion, que
//| debe confirmar la direccion de la operacion.
//|  - Hueco = apertura de hoy (D1) - cierre de ayer (D1), en ATR(14) diarios de ayer.
//|  - Si |hueco| >= InpHuecoMinAtr (y <= InpHuecoMaxAtr):
//|      sigue:    vela 1 a favor del hueco -> entra a favor; objetivo InpObjetivoR x riesgo.
//|      rellena:  vela 1 en contra del hueco -> entra en contra; objetivo = cierre de ayer.
//|  - Stop a InpStopAtr x ATR diario. Una operacion al dia. Cierra a InpCierreHora:InpCierreMin.
//| Horas de SERVIDOR FTMO (GMT+2/+3): la bolsa de Nueva York abre a las 16:30 todo el ano.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: hueco de apertura (hora de servidor) ---"
input int      InpModo          = 1;     // 1 = sigue el hueco, -1 = apuesta a que se rellena
input int      InpHoraApertura  = 16;    // hora de apertura de la sesion
input int      InpMinApertura   = 30;    // minuto de apertura de la sesion
input double   InpHuecoMinAtr   = 0.3;   // hueco minimo en ATR diario
input double   InpHuecoMaxAtr   = 3.0;   // hueco maximo en ATR diario (noticias extremas fuera)
input double   InpStopAtr       = 0.5;   // stop en ATR diario
input double   InpObjetivoR     = 2.0;   // objetivo en R (solo modo "sigue"; 0 = sin objetivo)
input int      InpCierreHora    = 22;    // cierre forzado (hora)
input int      InpCierreMin     = 45;    // cierre forzado (minuto)
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900701;

CTrade   trade;
int      hAtrD1;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   if(hAtrD1 == INVALID_HANDLE || (InpModo != 1 && InpModo != -1) || InpStopAtr <= 0)
      return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtrD1); }

ulong MiPosicion()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return t;
     }
   return 0;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;

   MqlDateTime dt;
   TimeToStruct(t, dt);
   int minutoDia = dt.hour * 60 + dt.min;

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(minutoDia >= InpCierreHora * 60 + InpCierreMin) trade.PositionClose(ticket);
      return;
     }
   if(diaOperado == dt.day_of_year) return;

   // Se decide en la vela que empieza justo despues de la primera vela de la sesion
   int apertura = InpHoraApertura * 60 + InpMinApertura;
   int periodoMin = PeriodSeconds(PERIOD_CURRENT) / 60;
   if(minutoDia != apertura + periodoMin) return;
   diaOperado = dt.day_of_year;

   datetime t1 = iTime(_Symbol, PERIOD_CURRENT, 1);
   MqlDateTime d1; TimeToStruct(t1, d1);
   if(d1.hour * 60 + d1.min != apertura || d1.day_of_year != dt.day_of_year) return;   // sin primera vela de hoy

   double abiertoHoy = iOpen(_Symbol, PERIOD_D1, 0), cierreAyer = iClose(_Symbol, PERIOD_D1, 1);
   double atr[];
   if(abiertoHoy <= 0 || cierreAyer <= 0 || CopyBuffer(hAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   // En CFD de acciones la vela D1 empieza en la apertura de la sesion; en indices de 23 h no:
   // se usa entonces la apertura de la primera vela de la sesion como "apertura de hoy".
   double abiertoSesion = iOpen(_Symbol, PERIOD_CURRENT, 1);
   double hueco = abiertoSesion - cierreAyer;
   if(MathAbs(hueco) < InpHuecoMinAtr * atr[0] || MathAbs(hueco) > InpHuecoMaxAtr * atr[0]) return;

   double o1 = iOpen(_Symbol, PERIOD_CURRENT, 1), c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   int dirHueco = hueco > 0 ? 1 : -1;
   int dirVela  = c1 > o1 ? 1 : (c1 < o1 ? -1 : 0);
   int dir = InpModo * dirHueco;                         // direccion de la operacion
   if(dirVela != dir) return;                            // la primera vela debe confirmarla

   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(dir > 0)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double tp = InpModo == -1 ? cierreAyer : (InpObjetivoR > 0 ? ask + InpObjetivoR * dist : 0);
      if(tp != 0 && tp <= ask) return;                   // el hueco ya se relleno
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), tp ? NormalizeDouble(tp, dig) : 0, "LAB_HuecoApertura");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double tp = InpModo == -1 ? cierreAyer : (InpObjetivoR > 0 ? bid - InpObjetivoR * dist : 0);
      if(tp != 0 && tp >= bid) return;
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), tp ? NormalizeDouble(tp, dig) : 0, "LAB_HuecoApertura");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
