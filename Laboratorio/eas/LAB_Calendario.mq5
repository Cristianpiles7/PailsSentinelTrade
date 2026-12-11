//+------------------------------------------------------------------+
//| LAB_Calendario.mq5 — EA de LABORATORIO (no se despliega en real)
//| Efectos de calendario clasicos, escritos ANTES de mirar datos (no se buscan horas
//| "buenas" a ciegas, que seria minar datos):
//|  InpModo = 1 "noche": compra a InpHoraEntrada y vende a InpHoraSalida del dia siguiente
//|            (la subida de los indices se concentra fuera de la sesion de contado).
//|  InpModo = 2 "cambio de mes": compra al cierre del dia (InpHoraEntrada) cuando quedan
//|            InpDiasAntes dias habiles o menos para fin de mes, y vende tras InpDiasDespues
//|            dias habiles del mes nuevo (flujos de nominas y fondos a principio de mes).
//|  InpModo = 3 "fin de semana": compra el viernes a InpHoraEntrada, vende el lunes a
//|            InpHoraSalida (cripto: la idea es ver si el fin de semana sube o baja; con
//|            InpDireccion = -1 vende).
//|  Stop de seguridad a InpStopAtr x ATR(14) diario. Siempre largo salvo InpDireccion = -1.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: efectos de calendario (hora de servidor) ---"
input int      InpModo          = 1;     // 1 noche, 2 cambio de mes, 3 fin de semana
input int      InpDireccion     = 1;     // 1 largo, -1 corto
input int      InpHoraEntrada   = 22;
input int      InpHoraSalida    = 16;
input int      InpDiasAntes     = 1;     // modo 2
input int      InpDiasDespues   = 3;     // modo 2
input double   InpStopAtr       = 2.0;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901001;

CTrade   trade;
int      hAtr;
datetime ultimaVela = 0;
datetime abiertaEn = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtr = iATR(_Symbol, PERIOD_D1, 14);
   if(hAtr == INVALID_HANDLE || InpModo < 1 || InpModo > 3 || (InpDireccion != 1 && InpDireccion != -1)) return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtr); }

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

// Dias habiles (lunes-viernes) que quedan del mes despues de 'dia' (sin contar 'dia')
int HabilesRestantes(const MqlDateTime &d)
  {
   int n = 0;
   datetime t = StructToTime(d);
   for(int k = 1; k <= 10; k++)
     {
      MqlDateTime x; TimeToStruct(t + k * 86400, x);
      if(x.mon != d.mon) break;
      if(x.day_of_week >= 1 && x.day_of_week <= 5) n++;
     }
   return n;
  }

// Dias habiles del mes en curso transcurridos hasta 'd' incluido
int HabilesDelMes(const MqlDateTime &d)
  {
   int n = 0;
   for(int dia = 1; dia <= d.day; dia++)
     {
      MqlDateTime x = d; x.day = dia; x.hour = 12; x.min = 0; x.sec = 0;
      TimeToStruct(StructToTime(x), x);
      if(x.day_of_week >= 1 && x.day_of_week <= 5) n++;
     }
   return n;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;
   MqlDateTime dt; TimeToStruct(t, dt);
   ulong ticket = MiPosicion();

   if(ticket > 0)
     {
      bool salir = false;
      if(InpModo == 1) salir = dt.hour == InpHoraSalida && t - abiertaEn > 3600;
      if(InpModo == 2) salir = dt.day < 20 && HabilesDelMes(dt) > InpDiasDespues && dt.hour >= InpHoraEntrada;
      if(InpModo == 3) salir = dt.day_of_week == 1 && dt.hour >= InpHoraSalida;
      if(t - abiertaEn > 10 * 86400) salir = true;      // nunca mas de 10 dias
      if(salir) trade.PositionClose(ticket);
      return;
     }

   bool entrar = false;
   if(InpModo == 1) entrar = dt.hour == InpHoraEntrada && dt.min == 0 && dt.day_of_week >= 1 && dt.day_of_week <= 4;
   if(InpModo == 2) entrar = dt.hour == InpHoraEntrada && dt.min == 0 && dt.day >= 20 && HabilesRestantes(dt) < InpDiasAntes + 1
                           && dt.day_of_week >= 1 && dt.day_of_week <= 5;
   if(InpModo == 3) entrar = dt.day_of_week == 5 && dt.hour == InpHoraEntrada && dt.min == 0;
   if(!entrar) return;

   double atr[];
   if(CopyBuffer(hAtr, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   bool ok;
   if(InpDireccion > 0)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      ok = trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_Calendario");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      ok = trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_Calendario");
     }
   if(ok) abiertaEn = t;
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
